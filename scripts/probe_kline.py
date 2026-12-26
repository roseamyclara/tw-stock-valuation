"""暫時：重抓兩檔比對、試跑每日更新。"""
import subprocess, sys
def sh(c):
    print("$", c, flush=True); subprocess.run(c, shell=True)
sh("cp -r ../docs/data/kline /tmp/before")
sh("rm -rf ../kline_raw && python kline.py fetch --group stock --codes 6696,6945 && python kline.py build --codes 6696,6945")
sh("diff -r /tmp/before ../docs/data/kline && echo SAME-AS-COMMITTED")
sh("python kline.py daily")
sh("diff -r /tmp/before ../docs/data/kline | cut -c1-600; cat ../docs/data/kline/index.json")
