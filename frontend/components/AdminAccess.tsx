"use client";
import { useEffect, useState } from "react";
export default function AdminAccess({english,onLogin}:{english:boolean;onLogin:(token:string)=>void}) {
  const t=(es:string,en:string)=>english?en:es;
  const [email,setEmail]=useState(""),[password,setPassword]=useState(""),[confirmation,setConfirmation]=useState(""),
    [setup,setSetup]=useState(false),[ready,setReady]=useState(false),[busy,setBusy]=useState(false),[message,setMessage]=useState("");
  useEffect(()=>{let active=true;fetch('/api/admin/setup',{cache:'no-store'}).then(r=>{if(!r.ok)throw Error();return r.json();}).then(data=>{if(active){setEmail(data.email);setSetup(data.setup_available);setReady(true);}}).catch(()=>{if(active)setMessage(t('No se pudo cargar el acceso Admin','Admin access unavailable'));});return()=>{active=false;};},[]);
  async function submit(){
    if(setup && password!==confirmation){setMessage(t('Las contraseñas no coinciden','Passwords do not match'));return;}
    setBusy(true);setMessage('');
    try{
      const r=await fetch(setup?'/api/admin/setup':'/api/admin/login',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({email,password,...(setup?{confirmation}:{})})});
      const data=await r.json();if(!r.ok)throw Error(typeof data.detail==='string'?data.detail:t('Revisa los campos','Check the fields'));
      setPassword('');setConfirmation('');onLogin(data.token);
    }catch(e){setMessage(e instanceof Error?e.message:'Error');}finally{setBusy(false);}
  }
  return <form className="admin-access-grid" onSubmit={e=>{e.preventDefault();submit();}}>
    {setup && <><h4>{t('Crear tu contraseña de administrador','Create your administrator password')}</h4><p>{t('Alta inicial del correo autorizado. Usa al menos 12 caracteres.','Initial setup for the authorized email. Use at least 12 characters.')}</p></>}
    <label>{t('Correo del administrador','Administrator email')}<input type="email" autoComplete="username" value={email} readOnly={setup} onChange={e=>setEmail(e.target.value)} required /></label>
    <label>{t(setup?'Nueva contraseña':'Contraseña','Password')}<input type="password" autoComplete={setup?'new-password':'current-password'} minLength={setup?12:undefined} maxLength={256} value={password} onChange={e=>setPassword(e.target.value)} required /></label>
    {setup && <label>{t('Confirmar contraseña','Confirm password')}<input type="password" autoComplete="new-password" minLength={12} maxLength={256} value={confirmation} onChange={e=>setConfirmation(e.target.value)} required /></label>}
    <button disabled={!ready||busy}>{t(setup?'Crear contraseña y entrar':'Ingresar',setup?'Create password and sign in':'Sign in')}</button><p role="status">{message}</p>
  </form>;
}
