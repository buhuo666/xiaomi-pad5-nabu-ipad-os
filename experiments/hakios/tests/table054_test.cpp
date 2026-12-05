// Reuse actual descriptor, visibility, indirect and render integration tests.
#include "render_test.cpp"
#include <cassert>
#include <fstream>
extern "C" int hackios053_table_control(int);
extern "C" int hackios053_table_metrics(uint64_t*,unsigned);
namespace hakios::metal {
struct Table053Access {
 static void pieces(CommandBuffer& cb){
  std::string why;CommandBuffer::Piece p;
  assert(cb.tablePiece053(&p,&why));
  for(unsigned i=0;i<1024;i++)assert(p.contents()[i]==0);
  for(unsigned i=1024;i<8192;i++)assert(p.contents()[i]==0xa5);
  assert(cb.piece(8192,&p,&why));for(unsigned i=0;i<8192;i++)assert(p.contents()[i]==0);
 }
};
}
int main(){
 setbuf(stdout,nullptr);uint64_t initial[9]={};assert(!hackios053_table_metrics(initial,9)&&initial[0]==1);int ran=0;
 const char* selected[]={
 "a_draw_pushes_a_fragment_constant_range_out_of_the_bound_buffer",
 "a_draw_loads_the_ubo_descriptors_an_ldc_reads_through",
 "a_draw_samples_a_texture_through_the_fs_prefetch",
 "a_draw_samples_a_texture_in_the_vertex_stage",
 "a_draw_binds_the_queues_null_texture_at_the_reserved_slot_over_anything_bound_there",
 "a_draw_that_reads_its_target_gets_the_target_as_a_texture_and_a_barrier_before_it",
 "a_stencil_attachment_is_the_s8_plane_and_its_test_the_draws_state",
 "an_occlusion_query_adds_the_draws_samples_to_its_word",
 "an_indirect_draw_reads_its_arguments_when_it_runs",
 "a_vertex_stage_reads_its_constant_table",
 "a_clear_in_gmem_comes_out_as_the_fill_does",
 "a_draw_samples_a_depth_texture_through_a_compare_sampler",
 "a_multisample_pass_in_tiles_clears_its_bins_and_the_store_resolves",
 "a_draw_in_a_multisample_tile_fetches_its_bin_and_tests_its_depth_there",
 "a_gmem_pass_of_more_draw_words_than_one_ib2_counts_runs_every_draw",
 "a_clear_without_a_draw_is_a_pass_of_its_own"};
 for(int mode:{0,1}){
  assert(!hackios053_table_control(mode));
  for(const auto& t:test::cases())for(const auto* wanted:selected)if(!strcmp(t.name,wanted)){
   int before=test::failures();t.run();printf("MODE %d %s %s%c",mode,before==test::failures()?"PASS":"FAIL",t.name,10);ran++;
  }
 }
 assert(ran==32&&test::failures()==0);
 {
  Rig r;std::string why;auto cb=r.queue->commandBuffer();
  assert(!hackios053_table_control(1));Table053Access::pieces(*cb);
  assert(!hackios053_table_control(0));Table053Access::pieces(*cb);
  cb->commit();cb->waitUntilCompleted();assert(cb->status()==CommandBuffer::kCompleted);
 }
 uint64_t counters[9]={};hackios053_table_metrics(counters,9);
 printf("PASS 32 selected render cases; poison remains outside 1KiB header; non-render pieces zero; mode transition retained; tables=%llu%c",(unsigned long long)counters[8],10);
 return 0;
}
