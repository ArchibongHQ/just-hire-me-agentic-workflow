import unittest
from pipeline.dispatch import plan_dispatch, status_label, checklist_at_approval, refill_dispatch
from pipeline.throughput import capacity_plan, BATCH_SIZE, MAX_WORKERS

class T(unittest.TestCase):
 def test_ring1_fit_priority(self):
  recs=[{"job_id":1,"site":"a.com","freshness_ring":"ring2","fit_score":99,"checklist_status":"passed"},
        {"job_id":2,"site":"b.com","freshness_ring":"ring1","fit_score":70,"checklist_status":"passed"},
        {"job_id":3,"site":"c.com","freshness_ring":"ring1","fit_score":80,"checklist_status":"passed"}]
  p=plan_dispatch(recs,max_running=2,cpu_count=8,load1=0)
  got=[a["job_id"] for a in p["assignments"] if a["status"]=="dispatched"]
  self.assertEqual(got,[3,2])
 def test_checklist_not_run_never_dispatched(self):
  p=plan_dispatch([{"job_id":1,"site":"a.com","checklist_status":"not_run"}],cpu_count=8,load1=0)
  self.assertEqual(p["assignments"][0]["status"],"checklist_pending")
 def test_checklist_at_approval_runs_immediately(self):
  r=checklist_at_approval({"job_id":1}, lambda pkt: {"passed":True,"items":[]})
  self.assertEqual(r["checklist_status"],"passed"); self.assertTrue(r["dispatch_ready"])
 def test_refill_fills_free_slots(self):
  recs=[{"job_id":i,"site":f"s{i}.com","checklist_status":"passed"} for i in range(1,8)]
  p=refill_dispatch(recs,running=3,completed=2,cpu_count=8,load1=0)
  self.assertEqual(p["report"]["dispatched"],7)  # cap 8, 1 still running, all 7 queued refill
 def test_status_label_auto_approved(self):
  self.assertEqual(status_label({"status":"approved","auto_approved":True}),"auto-approved")
  self.assertNotIn("awaiting",status_label({"status":"approved"}))
 def test_capacity_reverse(self):
  c=capacity_plan(arrivals_per_hour=10,service_minutes=30,backlog=60)
  self.assertGreater(c["clear_per_hour"],10); self.assertGreaterEqual(c["workers"],6)
  self.assertGreaterEqual(BATCH_SIZE,30); self.assertGreaterEqual(MAX_WORKERS,10)
if __name__=="__main__": unittest.main()
