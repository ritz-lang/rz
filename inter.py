"""inter.py <tag>...: user time of m/<tag>/ritz1 on toml.ritz, interleaved so host load hits every tag alike."""
import importlib.util, statistics, sys
s=importlib.util.spec_from_file_location("b", __file__.replace("inter.py","bench.py")); b=importlib.util.module_from_spec(s); s.loader.exec_module(b)
tags=sys.argv[1:]; t={k:[] for k in tags}
for i in range(15):
    for k in (tags if i%2 else tags[::-1]):
        t[k].append(b.run(f"{b.M}/{k}/ritz1" if hasattr(b,"M") else f"{__file__.rsplit('/',1)[0]}/m/{k}/ritz1", b.TOML*5, False)[1]/5*1000)
for k in tags: print(f"{k:12} min {min(t[k]):6.1f}  median {statistics.median(t[k]):6.1f} ms")
