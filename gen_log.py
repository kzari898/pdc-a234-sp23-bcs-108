"""Per-student synthetic access-log generator (deterministic by roll number).
Usage: python gen_log.py <roll> [out_file] [n_lines]"""
import sys, random, datetime
 
STATUSES = [200]*82 + [301]*3 + [302]*2 + [404]*10 + [500]*2 + [503]*1
PATHS = ["/index.html", "/api/items", "/login", "/images/logo.png",
         "/api/search", "/about", "/checkout", "/favicon.ico"]
 
def gen(roll, n=500_000):
    rnd = random.Random(roll)
    ips = [f"{rnd.randint(1,223)}.{rnd.randint(0,255)}.{rnd.randint(0,255)}.{rnd.randint(1,254)}"
           for _ in range(2000)]
    start = datetime.datetime(2026, 3, 12, 10, 0, 0)
    lines = []
    for i in range(n):
        ip = rnd.choice(ips)
        ts = (start + datetime.timedelta(seconds=i // 50)).strftime("%d/%b/%Y:%H:%M:%S")
        path = rnd.choice(PATHS)
        status = rnd.choice(STATUSES)
        nbytes = rnd.randint(200, 20000)
        lines.append(f'{ip} - - [{ts}] "GET {path} HTTP/1.1" {status} {nbytes}')
    return lines
 
if __name__ == "__main__":
    roll = sys.argv[1]
    out = sys.argv[2] if len(sys.argv) > 2 else "log.txt"
    n = int(sys.argv[3]) if len(sys.argv) > 3 else 500_000
    seed = sum(ord(c) for c in roll)
    lines = gen(seed, n)
    open(out, "w").write("\n".join(lines))
    print(f"wrote {len(lines)} lines to {out}")
