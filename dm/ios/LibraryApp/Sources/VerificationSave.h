#pragma once
#import <Foundation/Foundation.h>
#include "save_sync.h"
#include <stdlib.h>
#include <string.h>
#define DM_HAS_VERIFICATION_SAVE 1

// Explicit, single-title diagnostics only. The first mount and all game
// commits must see the temporary tree, including device data and size files.
// Take a snapshot before any guest or cloud worker can start.
static NSString *verificationRoot;
static const char *const verificationKeys[] = {"DM_SAVE", "DM_SAVE_SYNC", "DM_SAVE_BACKUPS"};
static NSString *verificationValues[3];

static void verificationSaveEnd(void) {
    if (!verificationRoot) return;
    for (unsigned i = 0; i < 3; ++i) {
        if (verificationValues[i]) setenv(verificationKeys[i], verificationValues[i].UTF8String, 1);
        else unsetenv(verificationKeys[i]);
        verificationValues[i] = nil;
    }
    [NSFileManager.defaultManager removeItemAtPath:verificationRoot error:NULL];
    verificationRoot = nil;
}

static int verificationSaveBegin(const char *title) {
    const char *request = getenv("DM_TONTON_TEST_SESSION");
    if (!request || !*request) return 1;
    if (!title || strcasecmp(request, title) || verificationRoot) return 0;
    const char *save = getenv("DM_SAVE");
    if (!save || *save != '/') return 0;
    NSString *path = [NSTemporaryDirectory() stringByAppendingPathComponent:@"TonTon-test-XXXXXX"];
    char root[PATH_MAX];
    if (![path getFileSystemRepresentation:root maxLength:sizeof root] || !mkdtemp(root)) return 0;
    verificationRoot = @(root);
    for (unsigned i = 0; i < 3; ++i) {
        const char *prior = getenv(verificationKeys[i]);
        verificationValues[i] = prior ? @(prior) : nil;
    }
    NSString *target = [verificationRoot stringByAppendingPathComponent:@"save"];
    for (int slot = 1; slot <= 8; ++slot) {
        NSString *suffix = slot == 1 ? @"" : [NSString stringWithFormat:@"_user%d", slot];
        NSString *from = [@(save) stringByAppendingString:suffix];
        NSString *to = [target stringByAppendingString:suffix];
        if (ss_snapshot_committed_unlocked(from.fileSystemRepresentation, to.fileSystemRepresentation)) {
            verificationSaveEnd();
            return 0;
        }
    }
    // Reject links before the guest can follow one back to a real save.
    __block BOOL failed = NO;
    NSDirectoryEnumerator *entries = [NSFileManager.defaultManager
        enumeratorAtURL:[NSURL fileURLWithPath:verificationRoot]
        includingPropertiesForKeys:@[NSURLIsSymbolicLinkKey] options:0
        errorHandler:^BOOL(NSURL *url, NSError *error) { failed = YES; return NO; }];
    for (NSURL *entry in entries) {
        NSNumber *link = nil;
        if (![entry getResourceValue:&link forKey:NSURLIsSymbolicLinkKey error:NULL] || !link || link.boolValue) {
            failed = YES; break;
        }
    }
    if (!entries || failed) { verificationSaveEnd(); return 0; }
    // Empty sync selects CloudKit in paid builds. Only "0" disables it.
    if (setenv("DM_SAVE_SYNC", "0", 1) || setenv("DM_SAVE_BACKUPS", "0", 1) ||
        setenv("DM_SAVE", target.fileSystemRepresentation, 1) || unsetenv("DM_TONTON_TEST_SESSION")) {
        verificationSaveEnd();
        return 0;
    }
    fprintf(stderr, "boot: isolated verification save for %s, cloud disabled\n", title);
    return 1;
}
