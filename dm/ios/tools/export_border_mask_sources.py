"""Build Tier 1 companions for the classic Metal border-mask-v1 loader.

Run after export_sampler_limit_sources. Only handle scalar float samples
whose border twins cannot be eliminated as dead declarations. Keep the
original libraries, reflection and unused-sampler proofs intact.
"""
import argparse
import copy
import importlib.util
import json
from pathlib import Path
import re

# The preparation tool may be loaded from a different checkout by file path.
# Always use the sampler proof implementation beside this exporter.
_spec = importlib.util.spec_from_file_location(
    "export_sampler_limit_sources", Path(__file__).with_name("export_sampler_limit_sources.py"))
_samplers = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(_samplers)
LIMIT, SCALAR_DECL = _samplers.LIMIT, _samplers.SCALAR_DECL
_check_preprocessor = _samplers._check_preprocessor
_masked_source, _struct_body = _samplers._masked_source, _samplers._struct_body
digest, sampler_count = _samplers.digest, _samplers.sampler_count


# The runtime uses the same transparent-black sampler and matching mip sizes
# for both reads. Every in-bounds R16Float texel is exactly 0.5, so twice the
# filtered red channel is the in-bounds weight. Apply the missing weight to
# all four components of the original, unmodified border colour.
HELPER = """
template<typename... A>
static inline float4 dm_bs_mask(float4 r, constant dm_border_t* b, uint i,
                               texture2d<float> mask, sampler s, A... a) {
    if ((b->mask >> i) & 1u)
        r += (1.0f - 2.0f * mask.sample(s, a...).x) * b->k[i];
    return r;
}
"""


# A 2D array uses the same spatial filter at every integer slice. The
# auxiliary texture needs one slice, even when the original has hundreds.
ARRAY_HELPER = """
template<typename... A>
static inline float4 dm_bs_mask(float4 r, constant dm_border_t* b, uint i,
                               texture2d_array<float> mask, sampler s,
                               float2 uv, uint, A... a) {
    if ((b->mask >> i) & 1u)
        r += (1.0f - 2.0f * mask.sample(s, uv, 0u, a...).x) * b->k[i];
    return r;
}
"""
CUBE_HELPER = HELPER.replace("texture2d<float>", "texturecube<float>")


def calls(text):
    """Read the generated dm_bs calls, preserving nested sample arguments."""
    for match in re.finditer(r"\bdm_bs\(spvDescriptorSet0\.", text):
        begin = match.start() + len("dm_bs(")
        depth = 1
        for end in range(begin, len(text)):
            depth += (text[end] == "(") - (text[end] == ")")
            if depth == 0:
                yield match.start(), end + 1, text[begin:end]
                break
        else:
            raise ValueError("Unbalanced border call")


def lower(source, meta):
    if meta.get("stage") != "ps" or "dm_bs_mask" in source or "render_target_array_index" in source:
        raise ValueError("Expected an unspecialized fragment entry")
    if "if (b->mask >> i & 1u) r = dm_bmix(r, t.sample(w, a...), b->k[i]);" not in source:
        raise ValueError("Unknown border helper")
    result = copy.deepcopy(meta)
    bindings = result["bindings"]
    by_name = {b["msl_name"]: b for b in bindings}
    if len(by_name) != len(bindings) or len({b["arg_id"] for b in bindings}) != len(bindings):
        raise ValueError("Ambiguous argument buffer")
    border = by_name.get("dm_border", {})
    if border.get("kind") != "border" or border.get("msl_type") != "constant dm_border_t*":
        raise ValueError("Missing border constants")
    count = sampler_count(meta)
    if count <= LIMIT:
        raise ValueError("No sampler conversion required")
    masked = _masked_source(source)
    _check_preprocessor(masked)
    begin, end = _struct_body(masked)
    decls = {m["name"]: m for m in SCALAR_DECL.finditer(masked, begin, end)}
    if len(decls) != count:
        raise ValueError("Sampler declarations disagree with reflection")
    occurrences = {}
    for start, stop, args in calls(masked):
        match = re.fullmatch(r"spvDescriptorSet0\.(\w+)\.sample\(spvDescriptorSet0\.(\w+), (.+)\), "
                             r"spvDescriptorSet0\.dm_border, (\d+)u, spvDescriptorSet0\.\1, "
                             r"spvDescriptorSet0\.\2_w, \3", args)
        if match:
            tex, sampler, coords, bit = match.groups()
            occurrences.setdefault(sampler, []).append((start, stop, tex, coords, int(bit)))

    edits, proof, shapes = [], [], set()
    # Retain existing proofs byte for byte and prefer smaller masks.
    types = ("texture2d<float>", "texture2d_array<float>", "texturecube<float>")
    def priority(binding):
        uses = occurrences.get(binding["msl_name"][:-2])
        ty = by_name.get(uses[0][2], {}).get("msl_type") if uses else None
        return types.index(ty) if ty in types else len(types)

    for twin in sorted(bindings, key=priority):
        name = twin["msl_name"]
        if not name.endswith("_w") or "border_bit" not in twin:
            continue
        base = name[:-2]
        sampler = by_name.get(base)
        uses = occurrences.get(base)
        if not sampler or not uses:
            continue
        texture = uses[0][2]
        tex = by_name.get(texture, {})
        bit = twin["border_bit"]
        if (type(bit) is not int or not 0 <= bit < 32 or
                tex.get("msl_type") not in types or tex.get("kind") != "tex" or
                sampler.get("kind") != "samp_tex" or type(tex.get("reg")) is not int or
                tex["reg"] != sampler.get("reg") or "border_bit" in sampler or
                twin.get("kind") != sampler["kind"] or twin.get("reg") != sampler.get("reg") or
                any(b.get("msl_type") != "sampler" or b["msl_name"] not in decls or
                    int(decls[b["msl_name"]]["aid"]) != b["arg_id"] for b in (sampler, twin)) or
                any(t != texture or i != bit for _, _, t, _, i in uses)):
            continue
        # Do not change a sampler also used by a gather, comparison, or a
        # different texture. Its clamp behaviour would no longer be proven.
        if any(len(re.findall(rf"\b{re.escape(n)}\b", masked)) != len(uses) + 1 for n in (base, name)):
            continue
        aid = twin["arg_id"]
        declaration = decls[name]
        ty = tex["msl_type"]
        if ty != types[0] and not re.search(
                rf"\b{re.escape(ty)}\s+{re.escape(texture)}\s*\[\[id\({tex['arg_id']}\)\]\]\s*;",
                masked[begin:end]):
            continue
        shapes.add(ty)
        edits.append((declaration.start(), declaration.end(), f"{ty} {name} [[id({aid})]];"))
        for start, stop, _, coords, _ in uses:
            main = f"spvDescriptorSet0.{texture}.sample(spvDescriptorSet0.{base}, {coords})"
            edits.append((start, stop, f"dm_bs_mask({main}, spvDescriptorSet0.dm_border, {bit}u, "
                                       f"spvDescriptorSet0.{name}, spvDescriptorSet0.{base}, {coords})"))
        proof.append(dict(mask_name=name, texture_name=texture, sampler_name=base, arg_id=aid, border_bit=bit))
        twin.clear()
        twin.update(tex, msl_name=name, arg_id=aid, border_mask=True)
        sampler.update(border_mask_sampler=True, border_bit=bit)
        if count - len(proof) == LIMIT:
            break
    if not proof:
        raise ValueError("No independent float border twins")
    for start, stop, replacement in sorted(edits, reverse=True):
        source = source[:start] + replacement + source[stop:]
    _, end = _struct_body(source)
    insert = source.index(";", end) + 1
    helpers = HELPER
    if types[1] in shapes:
        helpers += ARRAY_HELPER
    if types[2] in shapes:
        helpers += CUBE_HELPER
    source = source[:insert] + helpers + source[insert:]
    if sampler_count(result) > LIMIT:
        # A texture used only with read() can still have a sampler declaration.
        # Prove it dead across all entries, including the just-added helpers.
        # Argument IDs must stay fixed for the other bindings.
        source, pruning = _samplers.lower(source, result)
        removed = {b["arg_id"] for b in pruning["removed"]}
        result["bindings"] = [b for b in bindings if b["arg_id"] not in removed]
    return source, result, proof


def export(cache, libraries, output, chain):
    if cache.name != "b-" + chain or libraries.name != cache.name:
        raise ValueError("Cache and library chain mismatch")
    prior = json.loads((libraries / "sampler-limit-v1/manifest.json").read_text())
    if (prior.get("schema") != 1 or prior["chain"] != chain or
            prior["limit"] != LIMIT or prior["kind"] != "sampler-limit-v1"):
        raise ValueError("Incompatible sampler proof")
    output.mkdir(parents=True, exist_ok=True)
    records = {}
    for key, old in prior["shaders"].items():
        if old.get("supported") is not False:
            continue
        if not re.fullmatch(r"[a-f0-9]{16}_b", key):
            raise ValueError("Invalid shader key")
        original = (cache / (key + ".metal")).read_bytes()
        reflection = (libraries / (key + ".json")).read_bytes()
        meta = json.loads(reflection)
        hashes = dict(original_source_sha256=digest(original), reflection_sha256=digest(reflection),
                      base_library_sha256=digest((libraries / (key + ".metallib")).read_bytes()))
        if meta["key"] != key or meta["chain"] != chain or any(old[k] != v for k, v in hashes.items()):
            raise ValueError("Mismatched base resources for " + key)
        try:
            text, lowered, converted = lower(original.decode(), meta)
        except ValueError as exc:
            records[key] = dict(supported=False, reason=str(exc))
            continue
        data = text.encode()
        raw = json.dumps(lowered, separators=(",", ":")).encode()
        (output / (key + ".metal")).write_bytes(data)
        (output / (key + ".json")).write_bytes(raw)
        records[key] = dict(hashes, supported=True, proof="transparent-zero-r16-mask-v1", converted=converted,
                            source=key + ".metal", lowered_reflection=key + ".json",
                            source_sha256=digest(data), lowered_reflection_sha256=digest(raw),
                            original_sampler_count=sampler_count(meta),
                            remaining_sampler_count=sampler_count(lowered))
        if len(lowered["bindings"]) != len(meta["bindings"]):
            retained = {b["arg_id"] for b in lowered["bindings"]}
            records[key].update(proof="transparent-zero-r16-mask-pruned-v1",
                                removed=[b for b in meta["bindings"] if b["arg_id"] not in retained])
    manifest = dict(schema=1, kind="border-mask-v1", chain=chain, shaders=records)
    (output / "manifest.json").write_text(json.dumps(manifest, separators=(",", ":")) + "\n")
    return records


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    for arg in ("cache", "libraries", "output"):
        parser.add_argument(arg, type=Path)
    parser.add_argument("chain")
    args = parser.parse_args()
    export(args.cache, args.libraries, args.output, args.chain)
