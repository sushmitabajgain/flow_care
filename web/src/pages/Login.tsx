import { useState } from "react";
import { api, setToken } from "../api";
import { useAtom } from "jotai";
import { tokenAtom } from "../auth";

export default function Login(){
  const [email,setEmail]=useState(""); const [password,setPassword]=useState("");
  const [,setTok]=useAtom(tokenAtom);

  async function onSubmit(e: React.FormEvent){
    e.preventDefault();
    const form = new URLSearchParams(); form.set("username",email); form.set("password",password);
    const {data} = await api.post("/auth/token", form);
    setTok(data.access_token); setToken(data.access_token);
    alert("Signed in");
  }

  return (
    <form onSubmit={onSubmit} style={{display:"grid",gap:8,maxWidth:320,marginTop:16}}>
      <input placeholder="email" value={email} onChange={e=>setEmail(e.target.value)} />
      <input type="password" placeholder="password" value={password} onChange={e=>setPassword(e.target.value)} />
      <button>Sign in</button>
    </form>
  );
}
