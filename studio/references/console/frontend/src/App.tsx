import {useEffect,useState,type FormEvent} from 'react'
import {Boxes,ShoppingBag,ChartNoAxesCombined,LogOut,Search,Plus,Package,Layers3,Check,RefreshCw,Minus,ChevronRight,ShoppingCart,Pencil, X, TriangleAlert,Warehouse,ArrowRight} from 'lucide-react'
import settings from './project.json'
import {api,authorize} from './http'
import {Empty,IconArt,Money,Stats} from './widgets'

type Product={id:number,title:string,sku:string,units:number,price:number,active:boolean,revision:number}
type Order={id:number,user:string,created:string,amount:number,status:string,items:{product_id:number,title:string,quantity:number}[]}
type Me={id:number,name:string,role:'admin'|'buyer',token:string}
const blank={title:'',sku:'',price:0,units:0,id:0,active:true,revision:0}

function SignIn({onComplete}:{onComplete:(user:Me)=>void}){
 const [init,initialized]=useState<boolean|null>(null)
 const [register,mode]=useState(false)
 const [error,tell]=useState('')
 const [busy,loading]=useState(false)
 useEffect(()=>{api('setup').then(data=>{initialized(data.initialized);mode(!data.initialized)}).catch(e=>tell(e.message))},[])
 async function submit(e:FormEvent<HTMLFormElement>){
  e.preventDefault();loading(true)
  try{const data=Object.fromEntries(new FormData(e.currentTarget)); const u=await api<Me>(register?'signup':'login',data);authorize(u.token);onComplete(u)}
  catch(err){tell((err as Error).message)}finally{loading(false)}
 }
 return <main className="login">
  <section className="intro"><div className="wordmark"><Layers3/>{settings.title}</div>
    <div className="boxes"><i/><i/><i/></div>
    <h1>从入库到交付<br/>每一件都有记录。</h1><p>CATALOG　 /　 ORDERS　 /　 INSIGHTS</p></section>
  <form onSubmit={submit}>
    <small className="kicker">WORKSPACE</small>
    <h2 data-test="gate">{init===null?'正在连接…':register?init?'创建客户账号':'创建管理员账号':'登录工作台'}</h2>
    <p>{init===false?'首次创建的账号将负责管理商品和订单。':register?'注册后即可选购商品并追踪自己的订单。':'请输入工作空间的账号和密码。'}</p>
    <label>账号<input data-test="name" name="name" required autoComplete="username" placeholder="至少 2 个字符" minLength={2}/></label>
    <label>密码<input data-test="password" name="password" type="password" required placeholder="至少 8 个字符" minLength={8} autoComplete={register?'new-password':'current-password'}/></label>
    {error&&<p role="alert">{error}</p>}
    <button className="primary" data-test="enter" disabled={init===null||busy}>{busy?'连接中…':register?'创建并进入':'登录'}<ArrowRight/></button>
    {init&&<button className="quiet" type="button" data-test="switch" onClick={()=>mode(!register)}>{register?'已有账号，返回登录':'没有账号？注册客户账号'}</button>}
  </form>
 </main>
}

export default function App(){
 const [me,who]=useState<Me|null>(null)
 const [products,update]=useState<Product[]>([])
 const [orders,list]=useState<Order[]>([])
 const [sales,report]=useState<any>(null)
 const [query,search]=useState('')
 const [tab,show]=useState(0)
 const [edit,open]=useState<Product|null>(null)
 const [quant,change]=useState<Record<number,number>>({})
 const [msg,tell]=useState('')
 const [busy,loading]=useState(false)
 const [intent,key]=useState('')
 const admin=me?.role==='admin'
 const titles=admin?['商品与库存','订单管理','销售统计']:['商品目录','我的订单']
 async function refresh(){
  const [p,o,s]=await Promise.all([api('products'),api('orders'),admin?api('sales'):null])
  update(p);list(o);report(s)
 }
 useEffect(()=>{document.documentElement.style.setProperty('--accent',settings.accent);if(me)void refresh().catch(err=>tell(err.message))},[me])
 if(!me)return <SignIn onComplete={who}/>
 async function act(fn:()=>Promise<void>,message:string){
  if(busy)return
  loading(true);tell('')
  try{await fn();await refresh();tell(message)}catch(error){tell((error as Error).message)}finally{loading(false)}
 }
 function logout(){void api('logout',{}).catch(()=>{});authorize('');who(null);update([]);list([]);report(null);show(0);change({});tell('');search('');open(null);key('')}
 function save(e:FormEvent<HTMLFormElement>){
  e.preventDefault();if(!edit)return
  const data=Object.fromEntries(new FormData(e.currentTarget))
  const body={...data,units:Number(data.units),price:Math.round(Number(data.price)*100),...(edit.id?{revision:edit.revision,active:data.active==='on'}:{})}
  void act(async()=>{await api(edit.id?'products/'+edit.id:'products',body,edit.id?'PUT':'POST');open(null);search('')},'商品已保存')
 }
 function adjust(id:number,n:number){change({...quant,[id]:n});key(crypto.randomUUID())}
 const basket=products.filter(p=>p.active&&quant[p.id]>0)
 const matching=products.filter(item=>(item.title+' '+item.sku).toLowerCase().includes(query.toLowerCase()))
 const totalQty=products.filter(p=>p.active).reduce((n,p)=>n+p.units,0)
 const low=products.filter(p=>p.active&&p.units<5).length
 return <div className="shell">
 <aside><div className="wordmark"><Layers3/>{settings.title}</div>
 <nav>{titles.map((name,i)=>{const Icon=[Boxes,ShoppingBag,ChartNoAxesCombined][i];return <button data-test={'tab-'+i} className={tab===i?'active':''} onClick={()=>{show(i);tell('')}} key={name}><Icon/>{name}</button>})}</nav>
 <div className="profile"><span>{me.name[0]}</span><div><b>{me.name}</b><small data-test="role">{admin?'管理员':'客户'}</small></div><button title="退出登录" data-test="logout" onClick={logout}><LogOut/></button></div>
 </aside>
 <main>
 <header><div><small className="kicker">{['INVENTORY','ORDERS','SALES'][tab]}</small><h1 data-test="view">{titles[tab]}</h1></div><button title="刷新数据" onClick={()=>void act(async()=>{},'已刷新')}><RefreshCw/></button>
 {admin&&tab===0&&<button className="primary" data-test="new" onClick={()=>{open(blank);tell('')}}><Plus/>新增商品</button>}</header>
 {msg&&!edit&&<div role="status" data-test="notice">{msg}<button onClick={()=>tell('')}><X/></button></div>}
 {tab===0&&<>
 {admin&&<div className="metrics">
 <div><Package/><small>在售商品</small><strong data-test="product-count">{products.filter(p=>p.active).length}</strong></div>
 <div><Warehouse/><small>库存总量</small><strong data-test="units">{totalQty}</strong></div>
 <div><TriangleAlert/><small>低库存</small><strong>{low}</strong></div>
 </div>}
 <section className="card">
 <div className="card-head"><h3>所有商品 <small>{matching.length}</small></h3>
 <label className="search"><Search/><input aria-label="搜索商品" placeholder="名称或编码" value={query} onChange={e=>search(e.target.value)}/></label></div>
 {!matching.length?<Empty icon={Boxes} title={query?'没有匹配的商品':'暂无商品'} subtitle={admin?'点击新增商品，开始管理库存。':'商店还未上架商品。'}/>:<div data-test="products">
 {matching.map((p,i)=><div className="product" key={p.id}><IconArt index={p.id}/><div className="product-name"><b>{p.title}</b><small>{p.sku}</small></div>
 <span><Money cents={p.price}/></span>
 <span data-test={'stock-'+i} className={'badge '+(!p.active||p.units<5?'low':'')}>{!p.active?'已下架':'库存 '+p.units}</span>
 {admin?<button title="编辑商品" data-test={'edit-'+i} onClick={()=>open(p)}><Pencil/></button>:<div className="counter"><button disabled={!quant[p.id]} data-test={'minus-'+i} onClick={()=>adjust(p.id,quant[p.id]-1)}><Minus/></button><b>{quant[p.id]||0}</b><button data-test={'plus-'+i} disabled={(quant[p.id]||0)>=p.units} onClick={()=>adjust(p.id,(quant[p.id]||0)+1)}><Plus/></button></div>}
 </div>)}</div>}</section>
 {!admin&&basket.length>0&&<div className="basket"><ShoppingCart/>合计 <strong><Money cents={basket.reduce((n,p)=>n+p.price*quant[p.id],0)}/></strong>
 <button className="primary" data-test="checkout" disabled={busy} onClick={()=>void act(async()=>{await api('orders',{request_id:intent,items:basket.map(p=>({product_id:p.id,quantity:quant[p.id]}))});change({});key('');show(1)},'下单成功')}>提交订单<ChevronRight/></button></div>}
 </>}
 {tab===1&&<section className="card" data-test="orders">
 {!orders.length&&<Empty icon={ShoppingBag} title="暂无订单" subtitle="提交订单后可以在这里查看记录。"/>}
 {orders.map((o,i)=><article key={o.id}>
 <div className="flex"><b>订单 #{String(o.id).padStart(5,'0')}</b><small>{o.user} · {new Date(o.created).toLocaleString('zh-CN')}</small><span data-test={'status-'+i} className={'badge '+(o.status==='placed'?'':'muted')}>{o.status==='placed'?'已下单':'已取消'}</span></div>
 {o.items.map(line=><div className="line" key={line.product_id}>{line.title}<small> × {line.quantity}</small></div>)}
 <div className="flex"><Money cents={o.amount}/>{o.status==='placed'&&<button className="outline" data-test={'cancel-'+i} disabled={busy} onClick={()=>void act(async()=>{await api('orders/'+o.id+'/cancel',{})},'订单已取消，库存已恢复')}>取消订单</button>}</div>
 </article>)}</section>}
 {tab===2&&sales&&<Stats sales={sales}/>}
 </main>
 {edit&&<div className="cover"><form role="dialog" onSubmit={save}>
 <div className="flex"><h2>{edit.id?'编辑商品':'新增商品'}</h2><button type="button" aria-label="关闭" onClick={()=>open(null)}><X/></button></div>
 <label>商品名称<input data-test="title" name="title" required defaultValue={edit.title} maxLength={70}/></label>
 <label>商品编码<input data-test="sku" name="sku" required defaultValue={edit.sku} maxLength={30}/></label>
 <div className="pair"><label>单价（元）<input data-test="price" required name="price" type="number" min="0.01" step="0.01" defaultValue={edit.price?edit.price/100:''}/></label>
 <label>库存数量<input data-test="initial" required name="units" type="number" min="0" defaultValue={edit.units}/></label></div>
 {edit.id>0&&<label className="toggle"><input type="checkbox" name="active" defaultChecked={edit.active}/>在售</label>}
 {msg&&<p role="alert">{msg}</p>}
 <button className="primary" disabled={busy} data-test="save"><Check/>保存商品</button>
 </form></div>}
 </div>
}
