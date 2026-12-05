// SPDX-License-Identifier: MIT
#pragma once
#include <stdint.h>
#include <stddef.h>

namespace NabuGpuRootCopy {
// Only for CPU mappings of command-buffer memory, never register/MMIO access.
// Each source byte is read once; aligned loads cannot cross the supplied span.
// The destination is recorder-owned normal RAM; it need not be word aligned.
inline void copy(uint8_t *out,const volatile uint8_t *in,size_t n) {
    using Word = uint64_t __attribute__((__may_alias__));
    while(n && (reinterpret_cast<uintptr_t>(in) & (sizeof(Word)-1))) {
        *out++=*in++;--n;
    }
    while(n>=sizeof(Word)) {
        const Word word=*reinterpret_cast<const volatile Word *>(in);
        __builtin_memcpy(out,&word,sizeof(word));
        in+=sizeof(word);out+=sizeof(word);n-=sizeof(word);
    }
    while(n) {*out++=*in++;--n;}
}
}
