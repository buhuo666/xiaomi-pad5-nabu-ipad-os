// SPDX-License-Identifier: BSD-2-Clause-Patent
#pragma once

// Requires OriginalAESABI.h. The optional 2201 key is a port-local experiment,
// not an Apple UID key or an authorization credential. All crypto stays in the
// existing NativeAES CBC implementation; only key selection is translated.
static inline IOAESKeyData *nabu_aes_local_key(IOAESKeyData *key,
    const unsigned char *nonceKey,const unsigned char *fairplayKey,
    bool fairplayEnabled,IOAESKeyData &software)
{
    const unsigned char *local=nullptr;
    if(key && key->bits==128){
        if(key->selector==2212)local=nonceKey;
        else if(key->selector==2201 && fairplayEnabled)local=fairplayKey;
    }
    if(!local)return key;
    software=*key;
    for(unsigned i=0;i<16;++i)software.bytes[i]=local[i];
    software.selector=0;
    return &software;
}
