// clang -fobjc-arc -I.. t_verification_save.m ../save_sync.c -framework Foundation
#import "../../ios/LibraryApp/Sources/VerificationSave.h"
#include <assert.h>

int main(void) {
    @autoreleasepool {
        NSFileManager *fm = NSFileManager.defaultManager;
        NSString *root = [NSTemporaryDirectory() stringByAppendingPathComponent:NSUUID.UUID.UUIDString];
        NSString *save = [root stringByAppendingPathComponent:@"save"];
        NSData *original = [@"original" dataUsingEncoding:NSUTF8StringEncoding];
        NSData *progress = [@"autosave" dataUsingEncoding:NSUTF8StringEncoding];
        NSArray *paths = @[@"/slot", @"_user8/slot", @"_device/slot", @".size", @"_device.size"];
        for (NSString *suffix in paths) {
            NSString *file = [save stringByAppendingString:suffix];
            assert([fm createDirectoryAtPath:file.stringByDeletingLastPathComponent
                 withIntermediateDirectories:YES attributes:nil error:NULL]);
            assert([original writeToFile:file atomically:YES]);
        }
        setenv("DM_SAVE", save.fileSystemRepresentation, 1);
        setenv("DM_SAVE_SYNC", "cloudkit", 1);
        unsetenv("DM_SAVE_BACKUPS");
        unsetenv("DM_TONTON_TEST_SESSION");
        assert(verificationSaveBegin("game") && !verificationRoot);
        setenv("DM_TONTON_TEST_SESSION", "unrelated", 1);
        assert(!verificationSaveBegin("game") && !verificationRoot);
        setenv("DM_TONTON_TEST_SESSION", "game", 1);
        assert(verificationSaveBegin("game"));
        assert(!strcmp(getenv("DM_SAVE_SYNC"), "0") && !strcmp(getenv("DM_SAVE_BACKUPS"), "0"));
        assert(!getenv("DM_TONTON_TEST_SESSION"));
        NSString *temp = @(getenv("DM_SAVE"));
        assert(![temp isEqual:save]);
        for (NSString *suffix in paths) {
            NSString *file = [temp stringByAppendingString:suffix];
            assert([[NSData dataWithContentsOfFile:file] isEqual:original]);
            assert([progress writeToFile:file atomically:NO]);
            assert([[NSData dataWithContentsOfFile:[save stringByAppendingString:suffix]] isEqual:original]);
        }
        verificationSaveEnd();
        assert(![fm fileExistsAtPath:temp.stringByDeletingLastPathComponent]);
        assert(!strcmp(getenv("DM_SAVE"),save.fileSystemRepresentation));
        assert(!strcmp(getenv("DM_SAVE_SYNC"),"cloudkit") && !getenv("DM_SAVE_BACKUPS"));
        setenv("DM_TONTON_TEST_SESSION", "game", 1);
        assert([fm createSymbolicLinkAtPath:[save stringByAppendingPathComponent:@"link"]
                     withDestinationPath:save error:NULL]);
        assert(!verificationSaveBegin("game") && !verificationRoot);
        assert(!strcmp(getenv("DM_SAVE"),save.fileSystemRepresentation));
        assert([fm removeItemAtPath:root error:NULL]);
        puts("verification save test passed");
    }
}
