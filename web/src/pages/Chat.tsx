import { useState } from "react";
import { api } from "../api";

type Msg = { role:"system"|"user"|"assistant"; content:string };
export default function Chat(){
  const [msgs,setMsgs] = useState<Msg[]>([{role:"system",content:"You are a helpful health companion."}]);
  const [input,setInput] = useState("");

  async function send(){
    const newMsgs = [...msgs, {role:"user", content: input} as Msg];
    setMsgs(newMsgs); setInput("");
    const {data} = await api.post("/chat", {messages: newMsgs});
    const reply = data?.choices?.[0]?.message?.content ?? "(no reply)";
    setMsgs([...newMsgs, {role:"assistant", content: reply} as Msg]);
  }

  return (
    <div style={{padding:16, maxWidth:720}}>
      <div style={{display:"grid", gap:8}}>
        {msgs.filter(m=>m.role!=="system").map((m,i)=>(
          <div key={i}><b>{m.role}:</b> {m.content}</div>
        ))}
      </div>
      <div style={{marginTop:12}}>
        <input value={input} onChange={e=>setInput(e.target.value)} placeholder="Ask…"/>
        <button onClick={send}>Send</button>
      </div>
    </div>
  );
}
