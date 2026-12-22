const net = require("net");
const readline = require("readline");

const PORT = 9741;
const PRODUCT_INFO_PAYLOAD = {
  day: 1,
  hour: 0,
  min: 0,
  option: 0,
  id: "setup00000000000",
};

function send(host, port, payload, timeoutMs = 5000) {
  return new Promise((resolve, reject) => {
    const s = new net.Socket();
    let buf = Buffer.alloc(0);
    let done = false;
    const body = Buffer.from(JSON.stringify(payload), "utf-8");
    const hdr = Buffer.alloc(5);
    hdr.writeUInt8(0, 0);
    hdr.writeUInt32BE(body.length, 1);

    const finish = (fn, val) => {
      if (done) return;
      done = true;
      s.destroy();
      fn(val);
    };

    s.setTimeout(timeoutMs);
    s.connect(port, host, () => {
      s.write(Buffer.concat([hdr, body]));
    });

    s.on("data", (chunk) => {
      buf = Buffer.concat([buf, chunk]);
      if (buf.length < 5) return;
      const frameType = buf[0];
      const len = buf.readUInt32BE(1);
      if (buf.length < 5 + len) return;
      const slice = buf.subarray(5, 5 + len);
      if (frameType === 0x10) {
        return finish(resolve, { encrypted: true, bytes: len });
      }
      try {
        finish(resolve, JSON.parse(slice.toString("utf-8")));
      } catch (err) {
        finish(resolve, { raw: slice.toString("utf-8") });
      }
    });

    s.on("timeout", () => finish(reject, new Error("Connection timed out")));
    s.on("error", (err) => finish(reject, err));
    s.on("close", () => finish(reject, new Error("Connection closed with no reply")));
  });
}

const sleep = (ms) => new Promise((r) => setTimeout(r, ms));

async function finishRegistration(lanIp, speakerName) {
  console.log(`\nWaiting for speaker at ${lanIp}:${PORT} on your home network...`);
  let info = null;
  for (let i = 0; i < 60 && !info; i++) {
    try {
      info = await send(lanIp, PORT, { msg: "PRODUCT_INFO", data: PRODUCT_INFO_PAYLOAD }, 2000);
    } catch (err) {
      await sleep(1500);
    }
  }
  if (!info) {
    console.error(`Speaker did not answer at ${lanIp}:${PORT} within 90s.`);
    console.error(`Once it is online, run: node tools/setup_soundbar_wifi.js --finish ${lanIp} "${speakerName || "LG Speaker"}"`);
    return false;
  }

  const effectiveName = speakerName || info?.data?.info?.name || info?.data?.petname || "LG Speaker";
  console.log(`Speaker reachable on LAN. Sending SPK_ADD_SET (name="${effectiveName}")...`);
  const addRes = await send(lanIp, PORT, {
    msg: "SPK_ADD_SET",
    data: { name: effectiveName, icon: 0 },
  });
  console.log("SPK_ADD_SET response:", addRes);
  console.log("\nDone! Wi-Fi registration is locked in and the speaker should persist across reboots.");
  return true;
}

async function main() {
  const args = process.argv.slice(2);
  if (args[0] === "--finish") {
    const lanIp = args[1];
    const speakerName = args[2] || "";
    if (!lanIp) {
      console.error("Usage: node tools/setup_soundbar_wifi.js --finish <SPEAKER_LAN_IP> [SPEAKER_NAME]");
      process.exit(1);
    }
    try {
      const ok = await finishRegistration(lanIp, speakerName);
      process.exit(ok ? 0 : 1);
    } catch (err) {
      console.error("Error completing registration:", err.message);
      process.exit(1);
    }
  }

  console.log("=== LG Music Flow Speaker Setup & Wi-Fi Provisioning ===");
  console.log("Connect to the speaker's temporary Wi-Fi network (or connect via Ethernet).");
  console.log("Note for H3 (NP8340): unplug Ethernet and short-press Wi-Fi Setup until LED alternates white/red.");
  console.log("");

  const rl = readline.createInterface({
    input: process.stdin,
    output: process.stdout,
  });

  const question = (q, def) =>
    new Promise((resolve) => {
      rl.question(`${q}${def ? ` [${def}]` : ""}: `, (ans) => {
        resolve(ans.trim() || def);
      });
    });

  try {
    const host = await question("Speaker IP address", "192.168.5.100");

    console.log(`\nConnecting to speaker at ${host}:${PORT}...`);
    const infoRes = await send(host, PORT, {
      msg: "PRODUCT_INFO",
      data: PRODUCT_INFO_PAYLOAD,
    });

    if (infoRes && infoRes.data) {
      console.log(`Found: ${infoRes.data.modelname || "LG Music Flow"} (MAC: ${infoRes.data.info?.wirelessmac || "Unknown"})`);
    } else {
      console.log("Connected to speaker.");
    }

    const ssid = await question("\nHome Wi-Fi Network Name (SSID - 2.4GHz)", "");
    if (!ssid) {
      console.error("SSID cannot be empty.");
      process.exit(1);
    }

    const pwd = await question("Wi-Fi Password", "");
    const name = await question("Speaker Name (optional, press Enter to skip)", "");

    if (name) {
      console.log(`Setting speaker name to "${name}"...`);
      try {
        await send(host, PORT, {
          msg: "SPK_INFO_MODIFY",
          data: { name: name },
        });
        console.log("Name set successfully.");
      } catch (err) {
        console.log(`Note: SPK_INFO_MODIFY skipped/timed out (${err.message}); continuing with Wi-Fi setup.`);
      }
    }

    console.log(`Sending Wi-Fi credentials for "${ssid}"...`);
    const wifiRes = await send(host, PORT, {
      msg: "SHARE_HOME_INFO",
      data: { ssid: ssid, pwd: pwd, auth: 0 },
    });

    console.log("Response:", wifiRes);
    console.log("\n--- Step 2: Finish LAN Registration (SPK_ADD_SET) ---");
    console.log("Some models (such as H3 / NP8340) drop off Wi-Fi after ~90-120s unless SPK_ADD_SET is sent on your home LAN.");
    console.log("Reconnect your computer to your home Wi-Fi network, check the speaker's new LAN IP in your router, and enter it below.");
    const lanIp = await question("Speaker home LAN IP (press Enter to skip)", "");
    if (lanIp) {
      await finishRegistration(lanIp, name);
    } else {
      console.log("Skipped SPK_ADD_SET. If the speaker drops off Wi-Fi, run:");
      console.log(`  node tools/setup_soundbar_wifi.js --finish <SPEAKER_LAN_IP> "${name || "LG Speaker"}"`);
    }
  } catch (err) {
    console.error("\nError during setup:", err.message);
    console.log("Ensure your computer is connected to the speaker's Wi-Fi (default IP 192.168.5.100) or Ethernet cable.");
  } finally {
    rl.close();
  }
}

main();
