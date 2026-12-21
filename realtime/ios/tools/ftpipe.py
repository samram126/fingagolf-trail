import sys, cv2
# decode a clip to raw BGR on stdout; optional start end frames
p = sys.argv[1]; lo = int(sys.argv[2]) if len(sys.argv) > 2 else 0; hi = int(sys.argv[3]) if len(sys.argv) > 3 else 0
c = cv2.VideoCapture(p); i = 0; out = sys.stdout.buffer
while True:
    ok, f = c.read()
    if not ok: break
    if i >= lo and (not hi or i <= hi): out.write(f.tobytes())
    if hi and i > hi: break
    i += 1
