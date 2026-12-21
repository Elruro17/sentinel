"use client";
import {useCallback,useEffect,useRef,useState,type SetStateAction} from "react";

/** Keep the latest input, committing camera changes at most once per display frame. */
export function useFrameState<T>(initial:T):[T,(next:SetStateAction<T>)=>void]{
 const [value,commit]=useState(initial);
 const latest=useRef(initial),frame=useRef<number|null>(null);
 const set=useCallback((next:SetStateAction<T>)=>{
  latest.current=typeof next==='function'?(next as (previous:T)=>T)(latest.current):next;
  if(frame.current===null)frame.current=requestAnimationFrame(()=>{frame.current=null;commit(latest.current);});
 },[]);
 useEffect(()=>()=>{if(frame.current!==null)cancelAnimationFrame(frame.current);},[]);
 return [value,set];
}
