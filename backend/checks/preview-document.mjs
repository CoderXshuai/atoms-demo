// This script observes the preview. It cannot call platform commands or receive credentials.
const bridge = String.raw`<script>
(()=>{
 let enabled=false,hover,picked,old,undo
 const touched=new Set()
 function reconcile(){
   if(!touched.size)return
   for(const node of touched)if(!node.isConnected)touched.delete(node)
   if(!touched.size)parent.postMessage({type:'atoms:clean',nonce},'*')
 }
 new MutationObserver(reconcile).observe(document.documentElement,{childList:true,subtree:true})
 function dirty(e){
   if(enabled || !e.isTrusted)return
   touched.add(e.target)
   parent.postMessage({type:'atoms:dirty',nonce},'*')
 }
 addEventListener('input',dirty,true)
 addEventListener('change',dirty,true)
 // srcdoc resolves #links against the workbench URL. Never replace the preview
 // with that URL. Let the app handle its own routes and cancelled clicks.
 addEventListener('click',e=>{
   if(enabled||e.defaultPrevented||e.button!==0||e.metaKey||e.ctrlKey||e.altKey||e.shiftKey)return
   const link=e.target.closest?.('a[href]')
   if(!link||link.hasAttribute('download')||(link.target&&link.target!=='_self'))return
   const href=link.getAttribute('href').trim()
   if(!['#','/#','./#'].some(prefix=>href.startsWith(prefix)))return
   const fragment=href.slice(href.indexOf('#')+1)
   let id=fragment
   try{id=decodeURIComponent(fragment)}catch{}
   const destination=document.getElementById(id)||document.getElementsByName(id)[0]||
     ((!id||id.toLowerCase()==='top')&&document.documentElement)
   if(!destination)return
   e.preventDefault()
   destination.scrollIntoView({block:'start'})
   destination.focus?.({preventScroll:true})
 })
 const pending=new Map()
 const nonce='__PREVIEW_CHANNEL__'
 // Keep the frame in the host hit-test tree from its first layout. Reveal
 // application controls only after the child has produced its own surface.
 const curtain=document.createElement('style')
 curtain.textContent='html body{visibility:hidden!important;pointer-events:none!important}'
 document.head.append(curtain)
 const reveal=()=>{
   if(!curtain.isConnected)return
   curtain.remove()
   parent.postMessage({type:'atoms:painted',nonce},'*')
 }
 setTimeout(reveal,3500)
 addEventListener('load',()=>{
   requestAnimationFrame(()=>requestAnimationFrame(()=>setTimeout(reveal,180)))
 },{once:true})
 if('__STUDIO__'==='yes'){
   // Concurrent reads from a render share a single database checkpoint.
   const reads=new Map()
   function dispatch(message){
    if(message.method!=='GET'){parent.postMessage(message,'*');return}
    const key=message.token||''
    if(!reads.has(key)){
     reads.set(key,[])
     queueMicrotask(()=>{
       const list=reads.get(key)
       reads.delete(key)
       while(list.length){
        const group=list.splice(0,5)
        parent.postMessage({...group[0],batch:group.slice(1).map(r=>({id:r.id,path:r.path}))},'*')
       }
     })
    }
    reads.get(key).push(message)
   }
   window.fetch=async(input,init={})=>{
    if(typeof input!=='string'||!input.startsWith('/api/'))throw Error('只支持当前项目的 /api/ 请求')
    const id=crypto.randomUUID()
    const token=new Headers(init.headers).get('Authorization')?.replace(/^Bearer /,'')
    const body=init.body?JSON.parse(init.body):null
    return new Promise((resolve,reject)=>{
     const tid=setTimeout(()=>{pending.delete(id);reject(Error('服务启动超时'))},270000)
     pending.set(id,data=>{clearTimeout(tid);resolve(new Response(data.code===204?null:JSON.stringify(data.data),{status:data.code,headers:{'Content-Type':'application/json'}}))})
     dispatch({type:'atoms:invoke',nonce,id,path:input.slice(5),method:init.method||'GET',body,token})
    })
   }
 }
 function revert(){
   undo?.()
   undo=null
 }
 function trial({color,font_size,replacement}){
   revert()
   if(!picked?.isConnected)return
   // Change one property at a time. A render by the app always takes precedence.
   const node=picked.firstChild
   if(replacement&&typeof replacement==='string'&&replacement.length<=150&&node?.nodeType===3&&!node.nextSibling){
     const initial=node.data
     node.data=replacement
     undo=()=>{if(node.data===replacement)node.data=initial}
     return
   }
   const attr=/^#[a-f0-9]{6}$/i.test(color)?'color':
     Number.isInteger(font_size)&&font_size>=9&&font_size<=120?'font-size':''
   if(!attr)return
   const style=picked.style
   const before=style.getPropertyValue(attr),priority=style.getPropertyPriority(attr)
   style.setProperty(attr,attr==='color'?color:font_size+'px')
   const applied=style.getPropertyValue(attr)
   undo=()=>{
     if(style.getPropertyValue(attr)===applied&&!style.getPropertyPriority(attr))
       style.setProperty(attr,before,priority)
   }
 }
 function clear(){if(hover)hover.style.outline=old||'';hover=null}
 addEventListener('message',e=>{
   if(e.source!==parent || e.data?.nonce!==nonce) return
   if(e.data.type==='atoms:http'){pending.get(e.data.id)?.(e.data);pending.delete(e.data.id)}
   if(e.data.type==='atoms:pick'){enabled=!!e.data.enabled;clear()}
   if(e.data.type==='atoms:trial')trial(e.data)
   if(e.data.type==='atoms:revert')revert()
 })
 addEventListener('pointermove',e=>{
  if(!enabled||!(e.target instanceof HTMLElement)||e.target===hover)return
  clear();hover=e.target;old=hover.style.outline;hover.style.outline='2px solid #6651fa'
 },true)
 addEventListener('click',e=>{
   if(!enabled)return
   e.preventDefault();e.stopImmediatePropagation()
   const el=e.target.closest('[data-atom-line],[data-test],button,a,h1,h2,h3,p,label,span,div')
   if(!el)return
   revert()
   picked=el
   const tag=el.tagName.toLowerCase()
   const count=[...document.querySelectorAll('[data-atom-line]')].filter(x=>x.dataset.atomLine===el.dataset.atomLine&&x.dataset.atomCol===el.dataset.atomCol&&x.dataset.atomFile===el.dataset.atomFile).length
   parent.postMessage({type:'atoms:target',nonce,count:count||1,ui:el.dataset.atomUi,record:el.closest('[data-atom-key]')?.dataset.atomKey,file:el.dataset.atomFile,tag,target:(el.getAttribute('data-test')||el.id||el.getAttribute('class')||tag).slice(0,90),
     label:(el.innerText||el.getAttribute('aria-label')||tag).trim().slice(0,140),line:Number(el.dataset.atomLine||0),col:Number(el.dataset.atomCol||0)},'*')
 },true)
})()
</script>`

export const sandbox = 'allow-scripts allow-forms'

export function previewDocument(html, nonce, studio) {
  const script = bridge.replace('__PREVIEW_CHANNEL__', nonce).replace('__STUDIO__', studio ? 'yes' : 'no')
  return html.includes('</head>') ? html.replace('</head>', () => script + '</head>') : '<head>' + script + '</head>' + html
}
