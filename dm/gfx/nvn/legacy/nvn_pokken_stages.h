// The retained 1.3.3 cartridge predates the DRP reader. Its original 166
// stages stay on their own chain. Only missing keys may come from the
// additional signed DRP libraries, including their own reflection and variants.
#if DM_INDEPENDENT_PROGRAM_ID == 0x0100B3F000BE2000ull && defined(DM_RETAINED_INPUT_STAMP)
#define POKKEN_DRP_CHAIN "3fa577586319"
static NSSet<NSString *> *g_drp_keys;
static NSString *g_drp_folder, *g_drp_chain;

static void pokken_load_stages(void) {
    g_drp_keys = nil;
    NSString *root = [NSBundle.mainBundle.resourcePath stringByAppendingPathComponent:
                      @"GameResources/0100b3f000be2000/Resources/msl"];
    // A signed 60.619 baseline keeps its own stamp. Never reinterpret an
    // existing library as one produced by a newer translator.
    g_drp_chain = [[NSFileManager defaultManager] fileExistsAtPath:
                   [root stringByAppendingPathComponent:@"b-1deb92fd5515/drp.json"]]
                   ? @"1deb92fd5515" : @POKKEN_DRP_CHAIN;
    NSString *folder = [root stringByAppendingPathComponent:[@"b-" stringByAppendingString:g_drp_chain]];
    g_drp_folder = folder;
    NSData *data = [NSData dataWithContentsOfFile:[folder stringByAppendingPathComponent:@"drp.json"]];
    NSDictionary *stages = data ? [NSJSONSerialization JSONObjectWithData:data options:0 error:nil] : nil;
    if (![stages isKindOfClass:NSDictionary.class] || stages.count != 35) return;
    NSMutableSet *keys = [NSMutableSet set];
    for (NSString *key in stages) {
        NSString *stage = stages[key];
        if (key.length != 16 || strspn(key.UTF8String, "0123456789abcdef") != 16 ||
            (![stage isEqual:@"vertex"] && ![stage isEqual:@"pixel"])) return;
        if (!g_shmap[key]) [keys addObject:key];
    }
    for (NSString *key in keys) {
        g_shmap[key] = stages[key];
        // The old uniform bounds were proven only for the base set.
        [g_c1_full addObject:key];
    }
    g_drp_keys = [keys copy];
    MLOG("Pokken: added %lu signed DRP stages", (unsigned long)keys.count);
}

static NSString *stage_directory(NSString *key) {
    if (key.length >= 16 && [g_drp_keys containsObject:[key substringToIndex:16]])
        return g_drp_folder;
    return g_msl_dir;
}
#else
static inline NSString *stage_directory(NSString *key) { (void)key; return g_msl_dir; }
#endif
