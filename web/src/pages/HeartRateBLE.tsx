import { useState } from "react";
import { api } from "../api";

/**
 * Web Bluetooth notes:
 * - Works only in secure contexts (HTTPS) and user gesture is required.
 * - Standard Heart Rate Service UUID: 0x180D, Measurement Characteristic: 0x2A37.
 */
export default function HeartRateBLE(){
  const [hr, setHr] = useState<number|null>(null);

  async function connect(){
    // Browser support: Chrome/Edge/Android. Not supported in Safari/iOS.
    const device = await navigator.bluetooth.requestDevice({
      filters: [{ services: ['heart_rate'] }]
    });
    const server = await device.gatt!.connect();
    const service = await server.getPrimaryService('heart_rate');
    const char = await service.getCharacteristic('heart_rate_measurement');

    await char.startNotifications();
    char.addEventListener('characteristicvaluechanged', async (e: any) => {
      const dv = e.target.value as DataView;
      const bpm = dv.getUint8(1); // simplified parse
      setHr(bpm);
      try {
        await api.post("/vitals", {
          ts: new Date().toISOString(),
          hr: bpm,
          source: "web_ble"
        });
      } catch {}
    });
  }

  return (
    <div style={{padding:16}}>
      <button onClick={connect}>Connect Heart-rate Monitor</button>
      <div style={{marginTop:12}}>Current HR: {hr ?? "—"} bpm</div>
      <p style={{fontSize:12,opacity:0.75}}>
        Requires HTTPS and a user gesture to open the device chooser.
      </p>
    </div>
  );
}
