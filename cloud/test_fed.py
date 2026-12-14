import unittest
import datetime as dt
from fed_news import parse
from fed_signal import assess, REGIONS, RED, NAMES, ZONE

NOW=dt.datetime(2026,12,15,16,30,tzinfo=ZONE)
def example(p=96,tail=1,seq=(100,99,99,100),miss=(),stamp='2026-12-15 06:30',extra=None,now=NOW):
    reports=[dict(stamp='2026-12-14 06:30',p=75,tail={'1':0,'3':3}),
             dict(stamp=stamp,p=p,tail=({'1':0,'3':tail} if extra is None else extra))]
    raw={}
    for k in NAMES:
        if k not in miss:
            days=(10,11,14,15) if k in ('csi','hstech','hibor') else (9,10,11,14)
            values=seq.get(k,(100,99,99,100)) if isinstance(seq,dict) else seq
            raw[k]=dict(rows=list(zip(['2026-12-%02d'%n for n in days],values)),url='',name='')
    return assess(reports,raw,now)

def risk(**kwargs):
    return example(**kwargs)['state']

class FedTest(unittest.TestCase):
    def test_green(self):
        self.assertEqual(risk(),'green')
        self.assertEqual(risk(p=95),'watch')
        self.assertEqual(risk(seq={'spx':[100,101,100,99]}),'watch')
    def test_red(self):
        self.assertEqual(risk(tail=RED),'red')
        self.assertEqual(risk(extra={'1':RED}),'red')
        self.assertEqual(risk(extra={'1':0,'3':0,'4':RED}),'red')
        self.assertEqual(risk(tail=RED-.1),'green')
    def test_yellow(self):
        falling=[100,100,99,98]
        self.assertEqual(risk(p=90,seq=falling),'yellow')
        self.assertEqual(risk(p=75,seq=falling),'watch')
        self.assertEqual(risk(seq={'ixic':falling,'csi':falling}),'watch')
        self.assertEqual(risk(seq={'hstech':falling,'csi':falling}),'yellow')
        self.assertEqual(risk(tail=RED,seq=falling),'red')
    def test_gaps(self):
        self.assertEqual(risk(stamp='2026-12-14 10:13',tail=RED),'missing')
        self.assertEqual(risk(miss=['us2y']),'missing')
        self.assertEqual(risk(miss=['hibor'],tail=RED),'red')
        self.assertEqual(risk(extra={'1':0}),'missing')
        self.assertEqual(risk(now=dt.datetime(2027,1,28,3,tzinfo=ZONE)),'done')
    def test_separate_pricing(self):
        # A cumulative warning should not suppress a qualifying January verdict.
        d=example(p=96,tail=RED,seq={'spx':[100,98,96,99]})
        self.assertEqual(d['state'],'red')
        self.assertEqual(d['pricing']['confirmed'],['A股','港股'])
        self.assertEqual(d['regions']['美股']['pricing'],'未充分定价')
        self.assertEqual(d['regions']['港股']['pricing'],'已充分定价')
        self.assertEqual(example(p=95)['pricing']['summary'],'三地均未充分定价')
        self.assertEqual(example(p=95.1)['pricing']['summary'],'三地均已充分定价')
        self.assertEqual(example(p=80.4,tail=51.7)['pricing']['confirmed'],[])

    def test_pending_versus_unpriced(self):
        partial=example(miss=['ixic'])
        self.assertEqual(partial['pricing']['pending'],['美股'])
        self.assertEqual(partial['regions']['美股']['pricing'],'待核实')
        self.assertEqual(partial['regions']['A股']['pricing'],'已充分定价')
        stale=example(stamp='2026-12-14 09:00')
        self.assertEqual(len(stale['pricing']['pending']),3)
        closed=example(now=dt.datetime(2027,1,28,3,tzinfo=ZONE))
        self.assertEqual(closed['regions']['港股']['pricing'],'已结束')

    def test_per_market_reasons(self):
        data=example(p=80.4,seq={'ixic':[100,96,92,98],'csi':[100,105,99,100]})
        us=data['regions']['美股']
        self.assertEqual(us['checks'][0]['margin'],-2)
        self.assertTrue(us['checks'][0]['daily_pass'])
        self.assertFalse(us['checks'][0]['three_pass'])
        self.assertIn('纳综',us['reason'])
        self.assertIn('14.6',us['probability_reason'])
        self.assertIn('早于',us['timing_note'])
        a=data['regions']['A股']
        self.assertEqual(a['checks'][0]['margin'],0)
        self.assertIn('仅概率未达标',a['reason'])
        self.assertIn('日期未对齐',a['aux_reason'])
        self.assertIn('同期股指仍企稳',data['regions']['港股']['aux_reason'])
        self.assertIn('恰好',example(p=95)['regions']['港股']['probability_reason'])
        self.assertIn('均未下跌',example(p=96)['regions']['美股']['reason'])
        self.assertIn('数据待补',example(miss=['us2y'])['regions']['美股']['aux_reason'])
        self.assertEqual(example(miss=['spx'])['regions']['美股']['checks'],[])
        self.assertEqual(example(p=99,seq={'hstech':[100,110,120,115]})['regions']['港股']['checks'][0]['margin'],-5)

    def test_parser(self):
        def read(txt):
            return parse(dict(stamp='2026-12-15 07:35',name='test',url='https://example.com',text=txt))
        text='据CME“美联储观察”：美联储明年1月维持利率不变的概率为20%，加息25个基点的概率为65%，加息50个基点的概率为15%。到明年3月累计加息25个基点的概率为68%，累计加息50个基点的概率为30%，累计加息75个基点的概率为2%。'
        self.assertEqual(read(text)['p'],80)
        self.assertEqual(read(text)['tail'],{'1':15,'3':32})
        for t in [text.replace('CME',''),text.replace('20%','5%'),text.replace('1月','11月')]:
            self.assertIsNone(read(t))
if __name__=='__main__':
    unittest.main()
