"""Validate real ad hoc CodeDirectory page hashes and exact entitlements."""
import hashlib,plistlib,struct

def check_signature(binary,entitlements):
    data=binary.read_bytes();offset=32;signature=None
    for _ in range(struct.unpack_from('<I',data,16)[0]):
        command,size=struct.unpack_from('<II',data,offset)
        if command==0x1d:
            start,length=struct.unpack_from('<II',data,offset+8);signature=data[start:start+length]
        offset+=size
    assert signature is not None,'Missing LC_CODE_SIGNATURE'
    magic,_,count=struct.unpack_from('>III',signature);assert magic==0xfade0cc0
    directories=[];actual=None
    for index in range(count):
        _,position=struct.unpack_from('>II',signature,12+index*8)
        kind,size=struct.unpack_from('>II',signature,position);blob=signature[position:position+size]
        if kind==0xfade7171:actual=plistlib.loads(blob[8:])
        if kind==0xfade0c02:
            flags,hash_offset,_,_,slots,code_limit=struct.unpack_from('>6I',blob,12)
            hash_size,hash_type,_,page_exponent=struct.unpack_from('>4B',blob,36)
            assert flags&2,'Missing ad hoc flag'
            digest={1:hashlib.sha1,2:hashlib.sha256}[hash_type];page=1<<page_exponent
            for n in range(slots):
                expected=blob[hash_offset+n*hash_size:hash_offset+(n+1)*hash_size]
                assert digest(data[n*page:min((n+1)*page,code_limit)]).digest()[:hash_size]==expected
            directories.append({'flags':flags,'code_slots_verified':slots,'hash_type':hash_type})
    assert directories and actual==entitlements and 'get-task-allow' not in (actual or {})
    return directories
