# Order relay: let the hosted app place Delta orders

Delta only accepts trading API keys from **whitelisted Indian IP addresses** (docs.delta.exchange, "Generating an
API Key"). There is no setting to turn this off. Vercel's outbound IP changes on every request, so the hosted app
can't be whitelisted.

`relay.py` is a tiny forwarder that runs on **one machine with a fixed Indian IP**. The web app sends order calls to
it, and the relay signs them with the Delta key and forwards them to Delta. Anyone using the live link can then place
testnet orders.

- Standard library only (Python 3.9+). No packages to install.
- The Delta key lives only on the relay machine.
- Each call from the app is signed with a shared `RELAY_TOKEN` (HMAC-SHA256, valid for 30 s). The token itself is
  never sent.
- Only the order, position and balance paths are forwarded. Anything else is refused.

## Option A: free cloud VM in India (always on)

1. Create a free Oracle Cloud account (cloud.oracle.com). Choose home region **India West (Mumbai)** or
   **India South (Hyderabad)**.
2. Create an "Always Free" VM (Ubuntu), then give it a **reserved public IP**.
3. In the VM's security list, open TCP port 8787 for incoming traffic.
4. On the VM:
   ```bash
   curl -O https://raw.githubusercontent.com/darshanpatil150310/tail-xray/main/relay/relay.py
   export DELTA_API_KEY=...  DELTA_API_SECRET=...  RELAY_TOKEN=<long random string>
   nohup python3 relay.py > relay.log 2>&1 &
   curl http://localhost:8787/health
   ```
5. On demo.delta.exchange, edit the API key and add the VM's public IP to its whitelist.
6. In Vercel, under Settings → Environment Variables, add:
   - `DELTA_RELAY_URL` = `http://<VM public IP>:8787`
   - `RELAY_TOKEN` = the same random string

   Then redeploy.

The status strip on the site should now read **"Orders ready via fixed-IP relay"**.

## Option B: the presenting laptop (demo day only)

Whitelist the laptop's IP on demo.delta.exchange, put the key in `.env`, and run the whole app locally:
`uvicorn app.main:app`. It places orders directly with no relay. The relay only matters for the hosted link.
