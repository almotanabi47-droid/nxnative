// The signed 1.0.3 base uses loose files for 686 captured programs. The
// additional BND2 programs have their own translator and constant bounds.
#if DM_INDEPENDENT_PROGRAM_ID == 0x010029B0118E8000ull && defined(DM_RETAINED_INPUT_STAMP)
#define NFS_BND2_CHAIN "3fa577586319"
#define NFS_BND2_KEYS "54aedecad97540e6608acb1309e805de64d83771072eb08079a25406fd92b027"
static NSSet<NSString *> *g_nfs_keys;
static NSString *nonpoint_digest(NSData *data);

static void nfs_load_stages(NSString *base) {
    if (nvn_shader_image || g_shmap.count != 686 || strcmp(NVN_INPUT_CHAIN, "a3a5cfdab59c") ||
        strcmp(DM_RETAINED_INPUT_STAMP, "792e6d71b578") ||
        ![nonpoint_digest([base dataUsingEncoding:NSUTF8StringEncoding]) isEqual:
          @"17136808c1045cc81bde8b664af267fb7dd5a0da571b99d678fe50d66ad6ffb1"]) return;
    NSString *path = [g_msl_dir.stringByDeletingLastPathComponent stringByAppendingPathComponent:@"bnd2"];
    NSData *data = [NSData dataWithContentsOfFile:[path stringByAppendingString:@".json"]];
    if (![nonpoint_digest(data) isEqual:@NFS_BND2_KEYS]) return;
    NSDictionary *extra = [NSJSONSerialization JSONObjectWithData:data options:0 error:nil];
    if (![extra isKindOfClass:NSDictionary.class] || extra.count != 1468) return;
    for (NSString *key in extra) if (g_shmap[key]) return;
    NSString *stamp = @"010029B0118E8000 " NFS_BND2_CHAIN " " NFS_BND2_KEYS "\n";
    if (!nvn_shader_image_open(path, [stamp dataUsingEncoding:NSUTF8StringEncoding])) return;
    g_nfs_keys = [NSSet setWithArray:extra.allKeys];
    [g_shmap addEntriesFromDictionary:extra];
    [g_c1_full unionSet:g_nfs_keys];
    MLOG("NFS: added %lu signed BND2 stages", (unsigned long)extra.count);
}
#endif
