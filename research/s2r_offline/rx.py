"""Chuyển dữ liệu nhận thành DiagnosticArray trong bộ nhớ. Không tạo node."""
from dataclasses import asdict
from diagnostic_msgs.msg import DiagnosticArray, DiagnosticStatus, KeyValue
from mecanum_base_bridge.uart_v1_codec import decode_frame,parse_telemetry,TelemetryPacket
from mecanum_base_bridge.protocol_constants import MESSAGE_TELEMETRY

def decode(wire):
    frame=decode_frame(wire)
    if frame.message_type!=MESSAGE_TELEMETRY:raise ValueError('khác telemetry')
    return parse_telemetry(frame.payload)

def ticks(p):
    return p.ticks_fl,p.ticks_fr,p.ticks_rl,p.ticks_rr

def project(p,host_ns,session,previous=None):
    # Mốc host là lúc quan sát. Giữ đồng hồ MCU riêng, không tính age xuyên miền.
    boot,epoch,config,source,kind=session
    if kind not in ('HISTORICAL_REAL_FIELDS','SIM_OR_SYNTHETIC','RX_BYTES') or any(type(x)!=str or len(x)!=64 or any(c not in '0123456789abcdef' for c in x) for x in (source,config)):
        raise ValueError('nguồn')
    if type(p)!=TelemetryPacket or (boot,epoch)!=(p.mcu_boot_id,p.reset_epoch):
        raise ValueError('phiên')
    if type(host_ns)!=int or not 0<host_ns<2**31*10**9:raise ValueError('host')
    for v,b in zip(asdict(p).values(),(32,64,32,64,-64,-64,-64,-64,32,32,2),strict=True):
        if type(v)!=int or not ((0<=v<2**b) if b>0 else (-2**63<=v<2**63)):
            raise ValueError('miền số')
    if p.estop_aux_active>2:raise ValueError('trạng thái')
    fields=dict(**asdict(p),hardware_config_hash=config,source_sha256=source,source_kind=kind,host_observed_ns=host_ns)
    reason='BASELINE';dt=None
    if p.mcu_fault_bits or p.estop_aux_active==1:reason='FAULT'
    elif previous:
        a,t,s=previous
        ds=p.telemetry_sequence-a.telemetry_sequence
        if s!=session or (a.mcu_boot_id,a.reset_epoch)!=(boot,epoch):reason='SESSION'
        elif a.mcu_fault_bits or a.estop_aux_active==1:reason='BASELINE'
        elif ds!=1:
            reason='GAP' if ds>1 else 'ORDER_OR_WRAP'
            if ds>1:fields['lost_sequences']=ds-1
        elif t>=host_ns or a.mcu_monotonic_time_us>=p.mcu_monotonic_time_us:reason='CLOCK'
        elif any(not -2**63<=i-j<2**63 for i,j in zip(ticks(p),ticks(a))):reason='COUNTER'
        else:
            dt=p.mcu_monotonic_time_us-a.mcu_monotonic_time_us
            fields['dt_mcu_us']=dt
            reason='ADJACENT'
    msg=DiagnosticArray()
    msg.header.stamp.sec,msg.header.stamp.nanosec=divmod(host_ns,10**9)
    msg.status=[DiagnosticStatus(name='S2R/U6',level=DiagnosticStatus.WARN,message=reason,
        values=[KeyValue(key=k,value=str(v)) for k,v in fields.items()])]
    return msg,dt
