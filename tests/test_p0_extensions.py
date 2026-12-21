from clinical_qc.consistency import check_p0
from clinical_qc.schemas import ConsistencyReport

def base():
    return {'病历类型':'住院','住院信息':{'入院时间':'2020-01-01','出院时间':'2020-01-10'},'患者基本信息':{},'诊断信息':{}}
def ids(r): return {x['rule_id'] for x in check_p0(r)['issues']}

def test_classification_and_schema():
    r=base(); assert ConsistencyReport.model_validate(check_p0(r)).record_class=='inpatient'
    for label,kind in [('门诊','outpatient'),('急诊','emergency'),('门诊住院','unknown')]:
        r['病历类型']=label;r['住院信息']['出院时间']='2019-01-01'
        report=check_p0(r); assert report['record_class']==kind
        assert 'T-001' not in ids(r) and report['skipped_rule_groups']
    assert check_p0({})['record_class']=='unknown'
    r=base();r.pop('病历类型');assert check_p0(r)['record_class']=='inpatient'

def test_no_completeness_or_domain_checks():
    r=base();r['其他诊疗信息']={'血型':{'ABO血型':'任意值'}}
    r['出院信息']={'是否有出院31天内再住院计划':'是'}
    assert ids(r)==set()

def test_days_conventions():
    r=base()
    for n in [9,10]:
        r['住院信息']['实际住院天数']=str(n);assert 'T-002' not in ids(r)
    r['住院信息']['实际住院天数']='20';assert 'T-002' in ids(r)

def test_medication_order_and_discharge_exception():
    r=base();r['用药记录']=[{'开始时间':'2020-01-12','结束时间':'2020-01-11','用药状态':'出院带药'}]
    assert 'T-007' in ids(r) and 'T-006' not in ids(r)
    assert all(x['temporal_scope']=='after_discharge' for x in check_p0(r)['record_temporal_scopes'])
    r['用药记录'][0]['用药状态']='已执行';assert 'T-006' in ids(r)

def test_other_times_and_transfers():
    r=base();r['会诊记录']=[{'会诊时间':'2020-01-11'}]
    r['手术及操作记录']=[{'手术及操作日期':'2019-12-30'}]
    r['住院信息'].update({'转科记录':[{'转科时间':'2020-01-05','转入科室':'乙'},{'转科时间':'2020-01-03','转入科室':'甲'}],'出院科室':'丙'})
    assert {'T-005','T-006','T-012','T-013'} <= ids(r)

def test_homepage_hard_contradictions():
    r=base();r['其他诊疗信息']={'抢救情况':{'抢救次数':'1','抢救成功次数':'2'},'主要诊断治愈好转情况':'好转'}
    r['出院信息']={'离院方式':'死亡','是否有出院31天内再住院计划':'是','出院情况':'好转出院'}
    assert {'F-001','F-002','F-003'} <= ids(r)
    r['出院信息']={'离院方式':'死亡'};assert 'F-003' not in ids(r)

def test_demographic_conservative():
    r=base();r['患者基本信息']={'性别':'男','年龄':'40岁','新生儿出生体重（克）':'3000'}
    for value in ['无','不适用','未记录','妻子初潮13岁']:
        r['病史信息']={'月经史':value};assert not (ids(r)&{'B-003','B-004'})
    r['病史信息']={'月经史':'初潮13岁'};assert 'B-003' in ids(r)
    r['患者基本信息']['不足一周岁年龄（月）']='6';assert 'B-004' in ids(r)

def test_invalid_window_unknown():
    r=base();r['住院信息']['出院时间']='2019-01-01'
    r['会诊记录']=[{'会诊时间':'2020-01-20'}]
    assert check_p0(r)['record_temporal_scopes'][0]['temporal_scope']=='unknown'

def test_no_diagnosis_suffix_merge():
    r=base();r['诊断信息']={'出院主要诊断':{'诊断名称':'示例病'}};r['出院信息']={'出院诊断':['示例']}
    assert 'E-002' in ids(r)

def test_birthday_tolerance_direction():
    r=base();r['住院信息']['出院时间']='2020-04-01';r['患者基本信息']={'年龄':'40岁'}
    r['病程记录']=[{'记录时间':'2020-03-01','病情描述':'患者41岁。'}]
    assert 'B-002' not in ids(r)
    r['病程记录'][0]['病情描述']='患者39岁。';assert 'B-002' in ids(r)
