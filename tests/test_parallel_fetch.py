"""Offline regression tests for incremental index history."""
import datetime as dt
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'cloud'))
import parallel_fetch as pf


class IndexHistoryTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        root = Path(temp.name)
        replacement = patch.object(pf, 'ROOT', root)
        replacement.start()
        self.addCleanup(replacement.stop)
        self.symbol = 'sh000300'
        self.path = root / ('tx_daily_' + self.symbol + '.pkl')
        self.full = pd.DataFrame({k: range(1601) for k in pf.FIELDS})
        self.full['date'] = pd.bdate_range('2018-01-01', periods=len(self.full)).date
        self.today = self.full.date.iloc[-1]
        self.old = self.full.iloc[:-1].copy()
        self.old.attrs['symbol'] = self.symbol
        self.old.to_pickle(self.path)
        self.delta = self.full.tail(40).copy()

    def run_fetch(self, *responses):
        with patch.object(pf.ak, 'stock_zh_index_daily_tx', side_effect=responses) as request:
            result = pf.index_quotes(self.symbol, self.today)
        pd.testing.assert_frame_equal(result, self.full)
        pd.testing.assert_frame_equal(pd.read_pickle(self.path), self.full)
        return request

    def test_last_incomplete_day_is_replaced(self):
        self.old.loc[1599, 'close'] = 10
        self.old.to_pickle(self.path)
        start = self.old.date.iloc[-1] - dt.timedelta(days=60)
        self.run_fetch(self.delta).assert_called_once_with(
            symbol=self.symbol, start_date=start.strftime('%Y%m%d'),
            end_date=self.today.strftime('%Y%m%d'))

    def test_untrusted_overlap_requires_full_download(self):
        revised = self.delta.copy()
        revised.iloc[1, 0] += 1
        for bad in (revised, self.delta.drop(1580), self.delta.iloc[::-1],
                    pd.concat([self.delta, self.delta.tail(1)]), self.delta.tail(5)):
            with self.subTest(rows=len(bad)):
                self.old.to_pickle(self.path)
                request = self.run_fetch(bad, self.full.copy())
                self.assertEqual(request.call_count, 2)
                request.assert_called_with(symbol=self.symbol)

    def test_cold_corrupt_or_wrong_symbol(self):
        self.old.attrs['symbol'] = 'sh000001'
        self.old.to_pickle(self.path)
        for data in (self.path.read_bytes(), b'broken', None):
            if data is None:
                self.path.unlink()
            else:
                self.path.write_bytes(data)
            self.run_fetch(self.full.copy()).assert_called_once_with(symbol=self.symbol)

    def test_failure_never_substitutes_stale_cache(self):
        with self.assertRaises(TimeoutError):
            self.run_fetch(TimeoutError(), TimeoutError())
        with self.assertRaisesRegex(ValueError, 'history regressed'):
            self.run_fetch(self.delta.tail(1), self.full.iloc[100:])
        pd.testing.assert_frame_equal(pd.read_pickle(self.path), self.old)


if __name__ == '__main__':
    unittest.main()
