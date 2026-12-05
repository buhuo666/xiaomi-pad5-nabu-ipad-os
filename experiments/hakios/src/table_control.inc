namespace {
std::atomic<int> tableMode053{1};
std::atomic<uint64_t> tableCounters053[9]{};
void tableCount053(unsigned n,uint64_t v){tableCounters053[n].fetch_add(v,std::memory_order_relaxed);}
}
extern "C" __attribute__((visibility("default"))) int hackios053_table_control(int mode){
 if(mode!=0&&mode!=1)return 1;tableMode053.store(mode,std::memory_order_relaxed);return 0;
}
extern "C" __attribute__((visibility("default"))) int hackios053_table_metrics(uint64_t* out,unsigned n){
 if(!out||n<9)return 1;out[0]=tableMode053.load(std::memory_order_relaxed);
 for(unsigned i=1;i<9;i++)out[i]=tableCounters053[i].load(std::memory_order_relaxed);return 0;
}
