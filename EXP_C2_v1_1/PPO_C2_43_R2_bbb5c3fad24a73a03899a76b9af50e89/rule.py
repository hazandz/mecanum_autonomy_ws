def effect(a,b):
 delta=b-a
 sign=(delta>0)-(delta<0)
 crossing=int(b>=.1)-int(a>=.1)
 return dict(delta=delta,sign=sign,crossing=crossing,ref_ok=a>=.1,var_ok=b>=.1)
def label(rows):
 assert len(rows)==4
 s=rows[0]['sign']
 if s==0 or not all(q['sign']==s for q in rows):return 'NO_CLEAR_DISCRIMINATION'
 if all(q['crossing']==s for q in rows):return 'FULL_DISCRIMINATION'
 return 'PARTIAL_INFLUENCE'
def verdict(labels):
 if 'FULL_DISCRIMINATION' in labels:return 'CONTROLLED_FACTOR_FINDINGS'
 if 'PARTIAL_INFLUENCE' in labels:return 'PARTIAL_FACTOR_FINDINGS'
 return 'NO_CLEAR_FACTOR_DISCRIMINATION'
