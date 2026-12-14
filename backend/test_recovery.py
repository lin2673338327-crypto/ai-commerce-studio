"""隔离测试，数据库、对象存储与模型均不连接。"""
import os
import unittest
from datetime import timedelta
from pathlib import Path
from unittest.mock import patch, MagicMock
import sys
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/".deps"))
with patch.dict(os.environ, {key:"offline-test" for key in ("ARK_API_KEY","DATABASE_URL","APP_SESSION_SECRET")}):
    from app import worker, tasks


class Recovery(unittest.IsolatedAsyncioTestCase):
    def test_window(self):
        now = tasks.now()
        with patch.object(tasks,"now",return_value=now):
            for hours, expected in [(22,"persist"),(23,"regenerate"),(26,"regenerate")]:
                row=dict(status="persist_failed",ark_temp_url="mock",generated_at=now-timedelta(hours=hours),finished_at=now)
                self.assertEqual(tasks._retry_type(row),expected)
            self.assertFalse(tasks._within_persist_window(None))

    def test_schema(self):
        sql=Path(worker.__file__).with_name("schema.sql").read_text(encoding="utf8")
        self.assertLess(sql.index("CREATE TABLE IF NOT EXISTS gen_image"),sql.index("ALTER TABLE gen_image"))
        self.assertIn("ADD COLUMN IF NOT EXISTS generated_at",sql)

    async def exercise(self, mixed=False, expired=False):
        row=dict(status="uploading",id="1",pending_action="persist",ark_temp_url="mock",
                 generated_at=tasks.now()-timedelta(hours=26 if expired else 1))
        rows=[row]+([dict(id="2",status="generating")] if mixed else [])
        with patch.object(tasks,"task_images",return_value=rows), patch.object(tasks,"load_reference_rows",side_effect=OSError("offline")) as refs, patch.object(worker,"db") as db, patch.object(worker,"_persist",return_value=True) as save, patch.object(worker,"_finish_image_failure") as failed, patch.object(tasks,"recompute_task_status"), patch.object(worker,"ark") as model:
            db.fetch_one.return_value=row
            await worker.process_task(dict(id="test",snapshot={},output_format="png"))
            self.assertEqual(refs.call_count,int(mixed))
            self.assertEqual(failed.call_count,int(expired))
            self.assertEqual(save.call_count,int(not expired))
            self.assertEqual(model.mock_calls,[])

    def test_recover_upload(self):
        with patch.object(worker, "db") as db, patch.object(tasks,"recompute_task_status") as recompute:
            cur = db.tx.return_value.__enter__.return_value
            cur.fetchall.return_value = [{"id":"job-1"}]
            self.assertEqual(worker.recover_stuck_tasks(), 1)
            sql = cur.execute.call_args_list[1].args[0]
            self.assertIn("status='uploading' AND ark_temp_url IS NOT NULL",sql)
            self.assertIn("THEN 'persist'",sql)
            recompute.assert_called_once_with(cur,"job-1")

    async def test_only_save(self):
        await self.exercise()

    async def test_mixed(self):
        await self.exercise(mixed=True)

    async def test_expired(self):
        await self.exercise(expired=True)


if __name__=="__main__":
    unittest.main()

