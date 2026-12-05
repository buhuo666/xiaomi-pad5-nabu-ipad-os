"""Stage command-stream resource recording deduplication after GPU232 submit dedup."""
import json
from pathlib import Path
import shutil

PATCH='nabu-turnip-record-range-index.patch'
SOURCE_PATCH='turnip-record-range-index.patch'
HEADER='tu_resource_range_index.h'


def apply_record_range_index(sources: dict[str,str], reverse=False):
    sources=dict(sources)
    def replace(file,old,new):
        if reverse:old,new=new,old
        source=sources[file]
        if source.count(old)!=1:
            raise ValueError('Qualified range recording site changed: '+file+': '+old)
        sources[file]=source.replace(old,new,1)
    replace('tu_cs.h','#include "tu_knl.h"',
            '#include "tu_knl.h"\n#include "'+HEADER+'"')
    for header in ('tu_cs.h','tu_cmd_buffer.h'):
        replace(header,'   struct util_dynarray resource_ranges;',
                '   struct util_dynarray resource_ranges;\n   struct tu_resource_range_index resource_range_index;')
    old='''   const uint32_t count = util_dynarray_num_elements(&cs->resource_ranges, struct tu_resource_range);
   struct tu_resource_range *ranges = (struct tu_resource_range *)cs->resource_ranges.data;
   for (uint32_t i = count; i > 0 && count - i < 16; i--) {
      if (ranges[i - 1].iova == iova && ranges[i - 1].size == bytes) {
         ranges[i - 1].access |= access;
         return;
      }
   }

   struct tu_resource_range *range = (struct tu_resource_range *)
      util_dynarray_grow(&cs->resource_ranges, struct tu_resource_range, 1);
   if (!range) {
      tu_cs_set_error(cs, VK_ERROR_OUT_OF_HOST_MEMORY);
      return;
   }
   *range = {iova, bytes, access};'''
    replace('tu_cs.cc',old,
        '   if (!tu_resource_range_index_add(&cs->resource_range_index, &cs->resource_ranges,\n'
        '                                    {iova, bytes, access}))\n'
        '      tu_cs_set_error(cs, VK_ERROR_OUT_OF_HOST_MEMORY);')
    old='''   const uint32_t count = util_dynarray_num_elements(&cmd->resource_ranges, struct tu_resource_range);
   struct tu_resource_range *ranges = (struct tu_resource_range *)cmd->resource_ranges.data;
   for (uint32_t i = count; i > 0 && count - i < 16; i--) {
      if (ranges[i - 1].iova == range.iova && ranges[i - 1].size == range.size) {
         ranges[i - 1].access |= range.access;
         return;
      }
   }

   struct tu_resource_range *record = (struct tu_resource_range *)
      util_dynarray_grow(&cmd->resource_ranges, struct tu_resource_range, 1);
   if (!record) {
      vk_command_buffer_set_error(&cmd->vk, VK_ERROR_OUT_OF_HOST_MEMORY);
      return;
   }

   *record = range;'''
    replace('tu_cmd_buffer.cc',old,
        '   if (!tu_resource_range_index_add(&cmd->resource_range_index, &cmd->resource_ranges, range))\n'
        '      vk_command_buffer_set_error(&cmd->vk, VK_ERROR_OUT_OF_HOST_MEMORY);')
    for file,owner in (('tu_cs.cc','cs'),('tu_cmd_buffer.cc','cmd_buffer')):
        for operation,function in (('clear','clear'),('fini','finish')):
            anchor=f'   util_dynarray_{operation}(&{owner}->resource_ranges);'
            replace(file,anchor,anchor+f'\n   tu_resource_range_index_{function}(&{owner}->resource_range_index);')
    return sources


def stage_record_range_index(root: Path,work: Path):
    relative='patches/mesa/'+PATCH
    shutil.copyfile(root/'patches/nabu-vulkan'/SOURCE_PATCH,work/relative)
    path=work/'scripts/data/adreno-compiler-inputs.json'
    pins=json.loads(path.read_text())
    if relative in pins['patches']:
        raise ValueError('Range recording patch already staged')
    pins['patches'].append(relative)
    path.write_text(json.dumps(pins,indent=2)+'\n',encoding='utf-8',newline='\n')
    return dict(patch=relative,algorithm='hash exact address/size pairs, union their effective access',
        scope='one command stream or command buffer, cleared/reset/freed with its existing ranges',
        output='resource metadata only; no GPU command, memory allocation ownership or scheduling change',
        permission_equivalence='same effective access per original exact address/size pair; no adjacent/overlap merge',
        submit_dedup='GPU232 exact-triplet final submit dedup retained')
