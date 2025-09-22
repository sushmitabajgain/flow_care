import React from 'react'
import ReactDOM from 'react-dom/client'
import { BrowserRouter, Routes, Route, Navigate } from 'react-router-dom'
import App from './App'
import Login from './pages/Login'
import Chat from './pages/Chat'
import HeartRateBLE from './pages/HeartRateBLE'
import PeriodCalendar from './pages/PeriodCalendar'

ReactDOM.createRoot(document.getElementById('root')!).render(
  <React.StrictMode>
    <BrowserRouter>
      <Routes>
        <Route path="/" element={<App/>}>
          <Route index element={<Navigate to="/chat" />} />
          <Route path="login" element={<Login/>} />
          <Route path="chat" element={<Chat/>} />
          <Route path="hr" element={<HeartRateBLE/>} />
          <Route path="calendar" element={<PeriodCalendar/>} />
        </Route>
      </Routes>
    </BrowserRouter>
  </React.StrictMode>
)
