import importlib.util
from datetime import datetime
from pathlib import Path
import unittest
from unittest.mock import patch
from zoneinfo import ZoneInfo

spec = importlib.util.spec_from_file_location('local_receive', Path(__file__).with_name('local_receive.py'))
receiver = importlib.util.module_from_spec(spec)
spec.loader.exec_module(receiver)


class ValidateBundle(unittest.TestCase):
    def setUp(self):
        self.now = datetime(2026, 12, 23, 18, tzinfo=ZoneInfo('Asia/Jakarta'))
        self.bundle = dict(session='2026-12-23', captured_at=self.now.isoformat(), stocks=[
            dict(code=f'T{i}', source='IDX', date='20261223', close=100, captured_at=self.now.isoformat())
            for i in range(100)], indices=[dict(code='COMPOSITE', source='IDX', current=5000,
            captured_at=self.now.isoformat(), metadata=dict(time='16:00'))])

    def validate(self):
        with patch.object(receiver, 'expected_trading_date', return_value=self.now.date()):
            return receiver.validate(self.bundle, self.now)

    def test_valid(self):
        self.assertEqual(len(self.validate()[1]), 100)

    def test_duplicate(self):
        self.bundle['stocks'][1]['code'] = 'T0'
        with self.assertRaises(ValueError):
            self.validate()

    def test_stale(self):
        self.bundle['captured_at'] = '2026-12-23T17:00:00+07:00'
        with self.assertRaises(ValueError):
            self.validate()

    def test_wrong_stock_session(self):
        self.bundle['stocks'][0]['date'] = '20261222'
        with self.assertRaises(ValueError):
            self.validate()

    def test_index_before_close(self):
        self.bundle['indices'][0]['metadata']['time'] = '15:59'
        with self.assertRaises(ValueError):
            self.validate()

    def test_holiday(self):
        with patch.object(receiver, 'expected_trading_date', return_value=self.now.date().replace(day=22)):
            with self.assertRaises(ValueError):
                receiver.validate(self.bundle, self.now)


if __name__ == '__main__':
    unittest.main()
