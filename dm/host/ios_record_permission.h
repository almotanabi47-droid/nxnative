// Permission checks are separate from capture. Only the foreground, opted-in launcher requests access.
#pragma once
#import <AVFAudio/AVFAudio.h>

static inline AVAudioSessionRecordPermission dm_record_permission(void) {
    if (@available(iOS 17.0, tvOS 17.0, *)) {
        switch (AVAudioApplication.sharedInstance.recordPermission) {
            case AVAudioApplicationRecordPermissionGranted: return AVAudioSessionRecordPermissionGranted;
            case AVAudioApplicationRecordPermissionUndetermined: return AVAudioSessionRecordPermissionUndetermined;
            default: return AVAudioSessionRecordPermissionDenied;
        }
    }
    return AVAudioSession.sharedInstance.recordPermission;
}

static inline void dm_request_record_permission(void (^reply)(BOOL)) {
    if (@available(iOS 17.0, tvOS 17.0, *))
        [AVAudioApplication requestRecordPermissionWithCompletionHandler:reply];
    else
        [AVAudioSession.sharedInstance requestRecordPermission:reply];
}
