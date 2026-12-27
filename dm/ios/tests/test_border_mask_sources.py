"""Exercise the Tier 1 scalar border conversion without game data."""
import copy
import json
from pathlib import Path
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))
from export_border_mask_sources import digest, export, lower, sampler_count
from prepare_legacy_resources import prepare_masks
from validate_shader_companions import CompanionError, validate_manifest


def fixture():
    bindings = []
    declarations = []

    def add(kind, ty, name, **kw):
        aid = len(bindings)
        bindings.append(dict(kind=kind, msl_type=ty, msl_name=name, arg_id=aid, **kw))
        declarations.append(f"{ty} {name} [[id({aid})]];")

    add("tex", "texture2d<float>", "tex", reg=1)
    add("samp_tex", "sampler", "s", reg=1)
    add("samp_tex", "sampler", "s_w", reg=1, border_bit=0)
    add("border", "constant dm_border_t*", "dm_border")
    for i in range(15):
        add("samp_tex", "sampler", f"other{i}", reg=i + 2)
    source = """struct dm_border_t { uint mask; float4 k[32]; };
template<typename V, typename T, typename... A>
V dm_bs(V r, constant dm_border_t* b, uint i, T t, sampler w, A... a) {
    if (b->mask >> i & 1u) r = dm_bmix(r, t.sample(w, a...), b->k[i]);
    return r;
}
struct spvDescriptorSetBuffer0 {
%s
};
fragment float4 main0(constant spvDescriptorSetBuffer0& spvDescriptorSet0 [[buffer(0)]]) {
    return dm_bs(spvDescriptorSet0.tex.sample(spvDescriptorSet0.s, float2(0, 1)), spvDescriptorSet0.dm_border, 0u, spvDescriptorSet0.tex, spvDescriptorSet0.s_w, float2(0, 1));
}
""" % "\n".join(declarations)
    return source, dict(stage="ps", bindings=bindings, chain="sample", key="123456789abcdef0_b")


def mixed_fixture():
    source, meta = fixture()
    source = source.replace("sampler other0", "sampler dead [[id(32)]];\n    sampler other0")
    meta["bindings"].insert(4, dict(msl_type="sampler", msl_name="dead", kind="samp_tex",
                                    reg=23, arg_id=32))
    # Exercise all remaining samplers in a different entry.
    source += "\nvoid secondary() {\n" + "".join(
        f"    consume(spvDescriptorSet0.other{i});\n" for i in range(15)) + "}\n"
    return source, meta


class BorderMaskTests(unittest.TestCase):
    def test_combined_pruning_preserves_every_live_slot(self):
        source, meta = mixed_fixture()
        expected = [b["arg_id"] for b in meta["bindings"] if b["msl_name"] != "dead"]
        text, lowered, converted = lower(source, meta)
        self.assertEqual(1, len(converted))
        self.assertEqual(16, sampler_count(lowered))
        self.assertEqual(expected, [b["arg_id"] for b in lowered["bindings"]])
        self.assertNotIn("sampler dead", text)
        self.assertIn("sampler other0 [[id(4)]]", text)
        self.assertEqual(18, sampler_count(meta))
        with self.assertRaisesRegex(ValueError, "unused"):
            lower(source + "consume(spvDescriptorSet0.dead);", meta)
        with self.assertRaisesRegex(ValueError, "argument ID"):
            lower(source.replace("id(32)", "id(30)"), meta)

    def test_preserves_argument_ids_and_moves_border_bit(self):
        source, meta = fixture()
        old = copy.deepcopy(meta)
        text, result, converted = lower(source, meta)
        self.assertEqual(old, meta)
        self.assertEqual(sampler_count(result), 16)
        self.assertIn("texture2d<float> s_w [[id(2)]];", text)
        self.assertIn("dm_bs_mask(spvDescriptorSet0.tex.sample", text)
        self.assertIn("spvDescriptorSet0.s_w, spvDescriptorSet0.s, float2(0, 1)", text)
        self.assertEqual(converted, [dict(texture_name="tex", sampler_name="s", mask_name="s_w",
                                          border_bit=0, arg_id=2)])
        expected = copy.deepcopy(old)
        expected["bindings"][1].update(border_mask_sampler=True, border_bit=0)
        expected["bindings"][2] = dict(old["bindings"][0], arg_id=2, msl_name="s_w", border_mask=True)
        self.assertEqual(result, expected)

    def test_array_and_cube_keep_the_source_shape(self):
        for ty, args, sample in (
                ("texture2d_array<float>", "float2(0, 1), uint(7), level(2.0)",
                 "mask.sample(s, uv, 0u, a...)"),
                ("texturecube<float>", "float3(0, 1, 0), level(2.0)",
                 "mask.sample(s, a...)")):
            with self.subTest(ty=ty):
                source, meta = fixture()
                meta["bindings"][0]["msl_type"] = ty
                with self.assertRaises(ValueError):
                    lower(source, meta)
                source = source.replace("texture2d<float>", ty).replace("float2(0, 1)", args)
                text, result, proof = lower(source, meta)
                self.assertEqual(len(proof), 1)
                self.assertEqual(result["bindings"][2]["msl_type"], ty)
                self.assertIn(f"{ty} s_w [[id(2)]];", text)
                self.assertIn(f"{ty} mask, sampler s", text)
                self.assertIn(sample, text)
                self.assertIn(f"tex.sample(spvDescriptorSet0.s, {args})", text)
                self.assertEqual(sampler_count(result), 16)

    def test_refuses_unproven_calls_and_bindings(self):
        source, meta = fixture()
        for bad in (source.replace("s_w, float2(0, 1)", "s_w, float2(1, 0)"),
                    source.replace("0u,", "1u,"),
                    source + "\nuse(spvDescriptorSet0.s_w);",
                    source.replace("s_w [[id(2)", "s_w [[id(3)"),
                    source.replace("float2(0, 1));", "float2(0, 1);")):
            with self.assertRaises(ValueError):
                lower(bad, meta)
        for i, change in ((0, dict(reg=2)), (0, dict(msl_type="texture3d<float>")),
                          (1, dict(kind="samp")), (2, dict(border_bit=32))):
            altered = copy.deepcopy(meta)
            altered["bindings"][i].update(change)
            with self.assertRaises(ValueError):
                lower(source, altered)

    def test_mask_weight_matches_black_and_white_border_interpolation(self):
        for inside in (0, 0.125, 0.5, 0.75, 1):
            black = inside * 0.35
            white = black + 1 - inside
            mask = inside * 0.5
            for colour in (-0.5, 0, 0.2, 1, 4):
                self.assertAlmostEqual(black + (white - black) * colour, black + (1 - 2 * mask) * colour)

    def test_only_compatible_a10x_renderer_uses_mask_proofs(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            old = {"shader": {"supported": False}}
            self.assertEqual(prepare_masks(root, root, root, "sample", "a10x", old), [])
            self.assertEqual(prepare_masks(Path(__file__).resolve().parents[3], root, root,
                                           "sample", "m2", old), [])

    def test_export_pins_the_original_and_companion(self):
        self.check_export(*fixture(), pruned=False)

    def test_export_pins_combined_proof(self):
        self.check_export(*mixed_fixture(), pruned=True)

    def check_export(self, source, meta, pruned):
        key = meta["key"]
        with tempfile.TemporaryDirectory() as tmp:
            d = Path(tmp) / "b-sample"
            manifest = d / "sampler-limit-v1/manifest.json"
            manifest.parent.mkdir(parents=True)
            output = d / "border-mask-v1"
            raw = json.dumps(meta).encode()
            (d / (key + ".metal")).write_text(source)
            (d / (key + ".json")).write_bytes(raw)
            lib = d / (key + ".metallib")
            lib.write_bytes(b"library")
            record = dict(supported=False, original_source_sha256=digest(source.encode()),
                          reflection_sha256=digest(raw), base_library_sha256=digest(lib.read_bytes()))
            manifest.write_text(json.dumps(dict(schema=1, chain="sample", kind="sampler-limit-v1",
                                                 limit=16, shaders={key: record})))
            data = export(d, d, output, "sample")[key]
            self.assertTrue(data["supported"])
            for field in ("source", "lowered_reflection"):
                self.assertEqual(digest((output / data[field]).read_bytes()), data[field + "_sha256"])
            repo = Path(__file__).resolve().parents[3]
            self.assertEqual(prepare_masks(repo, d, d, "sample", "a10x", {key: record}), [key])
            spec = dict(directory="border-mask-v1", kind="border-mask-v1", required_records=[key])
            if pruned:
                self.assertEqual(data["removed"], [meta["bindings"][4]])
                path = output / "manifest.json"
                before = path.read_bytes()
                obj = json.loads(before)
                obj["shaders"][key]["removed"][0]["arg_id"] = 4
                path.write_text(json.dumps(obj))
                with self.assertRaisesRegex(CompanionError, "removal"):
                    validate_manifest(d, "sample", spec, {}, set())
                path.write_bytes(before)
            (output / data["lowered_reflection"]).write_text("{}")
            with self.assertRaisesRegex(CompanionError, "lowered_reflection_sha256 mismatch"):
                validate_manifest(d, "sample", spec, {}, set())
            lib.write_bytes(b"other")
            with self.assertRaisesRegex(ValueError, "Mismatched base"):
                export(d, d, output, "sample")


if __name__ == "__main__":
    unittest.main()
