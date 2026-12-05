"""Target-specific RTC calibration from bounded host UTC samples; no fixed offsets."""
import time
from core import require

COMMAND='cat /sys/class/rtc/rtc0/since_epoch; date +%s; cat /sys/class/rtc/rtc0/since_epoch'

def select(samples):
    stable=[]
    for s in samples:
        first,last=s['rtc_before'],s['rtc_after'];a,b=s['host_before'],s['host_after']
        require(0<=first<=last<=0xffffffff and 0<=b-a<=2,'RTC 采样或电脑时间不稳定，请核对电脑时间后继续。')
        if first==last:stable.append((a-first-1,b-first))
    require(len(stable)>=3,'RTC 没有至少三个稳定样本，未生成校准。')
    low=max(a for a,b in stable);high=min(b for a,b in stable)
    require(low<=high,'RTC 与电脑 UTC 样本不一致，未生成校准。')
    value=round((low+high)/2)
    require(0<value<1<<64,'RTC 校准值无效。')
    require(all(s['host_before']-3<=s['rtc_before']+value<=s['host_after']+3 for s in samples),
            'RTC 预测时间与电脑时间相差超过 3 秒。')
    return value

def capture(device,query):
    samples=[]
    for _ in range(5):
        start=time.time();values=query(device,COMMAND).split();end=time.time()
        require(len(values)==3,'RTC 采样回复不完整。')
        first,android,last=map(int,values)
        samples.append(dict(rtc_before=first,rtc_after=last,android_utc=android,host_before=start,host_after=end))
    return select(samples),samples
