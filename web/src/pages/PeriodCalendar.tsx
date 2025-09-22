import { useEffect, useMemo, useState } from "react";
import { api } from "../api";

type PeriodItem = {
  start_date: string; // ISO date
  end_date?: string | null;
  flow?: string | null;
  notes?: string | null;
};

type Stats = {
  avg_flowcare_days: number | null;
  avg_period_days: number | null;
  predicted_next_start: string | null;
};

function iso(d: Date){ return d.toISOString().slice(0,10); }

export default function PeriodCalendar(){
  const today = useMemo(()=> new Date(), []);
  const [month, setMonth] = useState(today.getMonth());
  const [year, setYear] = useState(today.getFullYear());
  const [items, setItems] = useState<PeriodItem[]>([]);
  const [stats, setStats] = useState<Stats>({avg_flowcare_days:null, avg_period_days:null, predicted_next_start:null});
  const [form, setForm] = useState<{start:string, end:string, flow:string, notes:string}>({
    start: iso(today), end: "", flow: "medium", notes: ""
  });

  async function refresh(){
    const {data} = await api.get("/periods");
    setItems(data.items || []);
    const s = await api.get("/periods/stats");
    setStats(s.data);
  }

  useEffect(()=>{ refresh(); },[]);

  function daysInMonth(y:number,m:number){ return new Date(y, m+1, 0).getDate(); }
  function isBetween(dateISO: string, startISO: string, endISO?: string|null){
    if(!startISO) return false;
    const d = new Date(dateISO); d.setHours(0,0,0,0);
    const s = new Date(startISO); s.setHours(0,0,0,0);
    if(!endISO){ return d.getTime() === s.getTime(); }
    const e = new Date(endISO); e.setHours(0,0,0,0);
    return d >= s && d <= e;
  }

  async function submit(e: React.FormEvent){
    e.preventDefault();
    const payload:any = { start_date: form.start + "T00:00:00Z" };
    if(form.end) payload.end_date = form.end + "T00:00:00Z";
    if(form.flow) payload.flow = form.flow;
    if(form.notes) payload.notes = form.notes;
    await api.post("/periods", payload);
    setForm({start: iso(new Date()), end:"", flow:"medium", notes:""});
    refresh();
  }

  const numDays = daysInMonth(year, month);
  const firstDOW = new Date(year, month, 1).getDay(); // 0=Sun
  const cells: {day:number|null, iso?:string}[] = [];
  for(let i=0;i<firstDOW;i++) cells.push({day:null});
  for(let d=1; d<=numDays; d++){
    const dtIso = iso(new Date(year, month, d));
    cells.push({day:d, iso: dtIso});
  }
  while(cells.length % 7 !== 0) cells.push({day:null});

  function prev(){ if(month===0){ setMonth(11); setYear(y=>y-1);} else setMonth(m=>m-1); }
  function next(){ if(month===11){ setMonth(0); setYear(y=>y+1);} else setMonth(m=>m+1); }

  function isPeriodDay(dayIso:string){
    return items.some(p => isBetween(dayIso, p.start_date, p.end_date || null));
  }

  return (
    <div style={{padding:16, maxWidth:900}}>
      <h2>Period Calendar</h2>
      <div style={{display:'flex', alignItems:'center', gap:8}}>
        <button onClick={prev}>◀</button>
        <div style={{minWidth:160, textAlign:'center', fontWeight:600}}>
          {new Date(year, month, 1).toLocaleString(undefined, {month:"long", year:"numeric"})}
        </div>
        <button onClick={next}>▶</button>
      </div>

      <div style={{display:'grid', gridTemplateColumns:'repeat(7, 1fr)', gap:6, marginTop:8}}>
        {["Sun","Mon","Tue","Wed","Thu","Fri","Sat"].map(d=>(
          <div key={d} style={{fontWeight:600, textAlign:'center'}}>{d}</div>
        ))}
        {cells.map((c, i)=>{
          const marked = c.iso ? isPeriodDay(c.iso) : false;
          return (
            <div key={i} style={{
              border:'1px solid #ddd', minHeight:72, borderRadius:8, padding:6,
              background: marked ? '#ffe3ec' : 'white'
            }}>
              <div style={{opacity:0.7}}>{c.day ?? ""}</div>
              <div style={{fontSize:12}}>{marked ? "Period" : ""}</div>
            </div>
          );
        })}
      </div>

      <h3 style={{marginTop:16}}>Log a period</h3>
      <form onSubmit={submit} style={{display:'grid', gap:8, maxWidth:420}}>
        <label>Start date <input type="date" value={form.start} onChange={e=>setForm(f=>({...f,start:e.target.value}))} /></label>
        <label>End date <input type="date" value={form.end} onChange={e=>setForm(f=>({...f,end:e.target.value}))} /></label>
        <label>Flow
          <select value={form.flow} onChange={e=>setForm(f=>({...f,flow:e.target.value}))}>
            <option value="light">light</option>
            <option value="medium">medium</option>
            <option value="heavy">heavy</option>
          </select>
        </label>
        <label>Notes <input value={form.notes} onChange={e=>setForm(f=>({...f,notes:e.target.value}))}/></label>
        <button>Save</button>
      </form>

      <div style={{marginTop:16, fontSize:14, lineHeight:1.6}}>
        <b>Stats:</b><br/>
        Avg flow care: {stats.avg_flowcare_days ?? "—"} days<br/>
        Avg period length: {stats.avg_period_days ?? "—"} days<br/>
        Predicted next start: {stats.predicted_next_start ?? "—"}
      </div>
    </div>
  );
}
