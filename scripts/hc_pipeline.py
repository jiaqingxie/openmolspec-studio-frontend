"""Run verified checkpoints as they finish downloading, then compare to preregistered holdout."""
import json,time,sys,subprocess
from rdkit import RDLogger
import torch
from online_api.hc_simply import FILES,ROOT
from scripts.hc_replay import SOURCES,run
def main():
    RDLogger.DisableLog('rdApp.*')
    torch.set_num_threads(2)
    pending=[('13C',2),('1H',2),('13C',1),('1H',1)]
    while pending:
        available=[p for p in pending if (ROOT/FILES[p[0]][p[1]][0]).is_file()]
        if not available:
            time.sleep(20)
            continue
        for n,c in available:
            print('available',n,c,time.ctime(),flush=True)
            for label in SOURCES[n]:
                run(n,c,label)
            pending.remove((n,c))
    subprocess.run([sys.executable,'-u','scripts/hc_compare.py'],check=True)
    subprocess.run([sys.executable,'-u','scripts/check_hc_worker.py'],check=True)
if __name__=='__main__':main()
