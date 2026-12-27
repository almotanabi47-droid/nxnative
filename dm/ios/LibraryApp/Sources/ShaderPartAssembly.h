#pragma once
#include <sys/stat.h>

// Shader delivery is recoverable from its archive. Keep a verified prefix on
// disk and reclaim only its corresponding verified transport parts. A crash
// before a part is synced leaves that part available to repair a partial write.
static uint64_t TTAssembleShaderParts(NSString *inbox, NSString *destination,
                                     NSArray *chunks, uint64_t total, NSString *sha) {
    NSFileManager *fm=NSFileManager.defaultManager;
    NSString *partial=[inbox stringByAppendingPathComponent:[@".shader-prefix-" stringByAppendingString:sha]];
    int dir=open(inbox.fileSystemRepresentation,O_RDONLY|O_DIRECTORY|O_NOFOLLOW);
    TTImportRequire(dir>=0,@"Cannot open shader inbox.");
    int out=-1;
    uint64_t at=0,reclaimed=0;
    @try {
        out=openat(dir,partial.lastPathComponent.fileSystemRepresentation,O_RDWR|O_CREAT|O_NOFOLLOW|O_NONBLOCK,0600);
        if(out<0&&errno==ENOSPC)TTImportOutOfSpace(TTImportLargestPart(chunks));
        struct stat written;
        TTImportRequire(out>=0&&fstat(out,&written)==0&&S_ISREG(written.st_mode)&&written.st_nlink==1&&written.st_size>=0&&
            (uint64_t)written.st_size<=total,@"Invalid shader prefix.");
        uint64_t have=(uint64_t)written.st_size;
        CC_SHA256_CTX whole;CC_SHA256_Init(&whole);
        uint8_t bytes[65536];
        for(NSDictionary *chunk in chunks){
            uint64_t len=[chunk[@"bytes"] unsignedLongLongValue], end=at+len;
            const char *part=[chunk[@"file"] fileSystemRepresentation];
            int in=openat(dir,part,O_RDONLY|O_NOFOLLOW|O_NONBLOCK);
            BOOL present=in>=0;
            @try {
                TTImportRequire(present||(errno==ENOENT&&have>=end),@"A shader transport part is missing.");
                struct stat before;
                if(present)TTImportRequire(fstat(in,&before)==0&&S_ISREG(before.st_mode)&&
                    (uint64_t)before.st_size==len,@"Invalid shader transport part.");
                BOOL append=have<end;
                if(append&&have>at)TTImportRequire(ftruncate(out,(off_t)at)==0,@"Cannot roll back interrupted shader write.");
                CC_SHA256_CTX piece;CC_SHA256_Init(&piece);
                uint64_t nread=0;
                while(nread<len){
                    size_t take=(size_t)MIN(sizeof(bytes),len-nread);
                    ssize_t n=append?read(in,bytes,take):pread(out,bytes,take,(off_t)(at+nread));
                    if(n<0&&errno==EINTR)continue;
                    TTImportRequire(n>0,@"Cannot read shader part or prefix.");
                    CC_SHA256_Update(&piece,bytes,(CC_LONG)n);CC_SHA256_Update(&whole,bytes,(CC_LONG)n);
                    if(append){
                        ssize_t done=0;
                        while(done<n){
                            ssize_t put=pwrite(out,bytes+done,(size_t)(n-done),(off_t)(at+nread+done));
                            if(put<0&&errno==EINTR)continue;
                            if(put<0&&errno==ENOSPC)TTImportOutOfSpace(TTImportLargestPart(chunks));
                            TTImportRequire(put>0,@"Cannot write shader prefix.");
                            done+=put;
                        }
                    }
                    nread+=(uint64_t)n;
                }
                if(![TTImportDigest(&piece) isEqual:chunk[@"sha256"]]){
                    if(append){TTImportRequire(ftruncate(out,(off_t)at)==0&&fsync(out)==0,@"Cannot retain verified shader prefix.");}
                    TTImportRequire(NO,@"Shader part or prefix checksum does not match.");
                }
                if(append||present){
                    if(fsync(out)<0){
                        if(errno==ENOSPC)TTImportOutOfSpace(TTImportLargestPart(chunks));
                        TTImportRequire(NO,@"无法同步着色器分块。");
                    }
                    if(append)have=end;
                }
                if(present){
                    struct stat entry;
                    TTImportRequire(fstatat(dir,part,&entry,AT_SYMLINK_NOFOLLOW)==0&&S_ISREG(entry.st_mode)&&
                        entry.st_ino==before.st_ino&&entry.st_dev==before.st_dev&&entry.st_size==before.st_size,
                        @"Shader transport part changed during import.");
                    // On resume the prefix was read instead of the original part.
                    // Only reclaim the duplicate if its bytes also verify.
                    if(!append){
                        CC_SHA256_CTX duplicate;CC_SHA256_Init(&duplicate);ssize_t n;uint64_t count=0;
                        while((n=read(in,bytes,sizeof(bytes)))>0){count+=(uint64_t)n;CC_SHA256_Update(&duplicate,bytes,(CC_LONG)n);}
                        TTImportRequire(n==0&&count==len&&[TTImportDigest(&duplicate) isEqual:chunk[@"sha256"]],@"Duplicate shader part failed verification.");
                    }
                    struct stat finalPart;
                    TTImportRequire(fstatat(dir,part,&finalPart,AT_SYMLINK_NOFOLLOW)==0&&S_ISREG(finalPart.st_mode)&&
                        finalPart.st_dev==before.st_dev&&finalPart.st_ino==before.st_ino&&finalPart.st_size==before.st_size,
                        @"Shader transport part changed before removal.");
                    TTImportRequire(unlinkat(dir,part,0)==0,@"Cannot reclaim verified shader part.");
                    reclaimed+=len;
                }
                at=end;
            }@finally{if(present)close(in);}
        }
        TTImportRequire(at==total&&[TTImportDigest(&whole) isEqual:sha]&&fsync(out)==0,@"Complete shader image failed verification.");
        struct stat pathState, fileState;
        TTImportRequire(fstat(out,&fileState)==0&&fstatat(dir,partial.lastPathComponent.fileSystemRepresentation,&pathState,AT_SYMLINK_NOFOLLOW)==0&&
            S_ISREG(pathState.st_mode)&&pathState.st_dev==fileState.st_dev&&pathState.st_ino==fileState.st_ino&&
            (uint64_t)pathState.st_size==total,@"Shader prefix changed before publication.");
        NSError *error=nil;
        TTImportRequire([fm moveItemAtPath:partial toPath:destination error:&error],error.localizedDescription);
        return reclaimed;
    }@finally{if(out>=0)close(out);close(dir);}
}
