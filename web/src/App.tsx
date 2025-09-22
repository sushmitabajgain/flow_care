import { Outlet, Link } from "react-router-dom";
export default function App(){
  return (
    <div style={{padding:16}}>
      <nav style={{display:"flex", gap:12}}>
        <Link to="/chat">Chat</Link>
        <Link to="/hr">Heart Rate (BLE)</Link>
        <Link to="/login">Login</Link>
        <Link to="/calendar">Calendar</Link>
      </nav>
      <Outlet/>
    </div>
  )
}
