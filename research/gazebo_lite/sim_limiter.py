"""Q23. Mã SI, trạng thái bất biến, giao ba khoảng theo I08 và dự phòng K."""
from limiter import B, C, REST, U, decode, norm, require, reserve, upper, valid, velocity

SIM_SEND = (250000, 200000, 250000)

def operating_limit(config):
    require(type(config) is dict and set(config)=={"version","cap_micro_si"} and
            type(config["version"]) is str and config["version"]=="B23_SIM_OP_V1","phiên bản SIM")
    caps=config["cap_micro_si"]
    require(type(caps) is list and len(caps)==3 and
            all(type(x) is int and 0<=x<=m for x,m in zip(caps,SIM_SEND)),"trần SIM")
    return tuple(caps)

def _valid(i,u,b,limit):
    return (type(u) is type(b) is int and abs(u)<=limit[i] and abs(b)<=B[i] and
            abs(u+((b>0)-(b<0))*reserve(abs(b),C[i]))<=limit[i])

def _axis(i,u,b,z,limit):
    require(_valid(i,u,b,limit) and type(z) is int and abs(z)<=U[i],"K hoặc đích")
    a=max(b-C[i],-upper(limit[i]+u,i))
    h=min(b+C[i],upper(limit[i]-u,i))
    require(a<=h,"giao rỗng")
    d=min(max(z-u,a),h)
    require(_valid(i,u+d,d,limit),"K sau")
    return u+d,d

def update(state,z,dt_ns,*,sim_op=None):
    require(type(dt_ns) is int and dt_ns==20000000,"dt")
    limit=U if sim_op is None else operating_limit(sim_op)
    result=tuple(_axis(i,*s,t,limit) for i,s,t in zip(range(3),state,z,strict=True))
    if sim_op is not None:
        require(all(valid(i,*s) and abs(s[0])<=SIM_SEND[i]
                    for i,s in enumerate(result)),"giới hạn cứng")
    require(result[0][0]**2+result[1][0]**2<=102500000000,"chuẩn phẳng")
    return result
