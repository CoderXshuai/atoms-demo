import {Package,Shirt,Lamp,BookOpen,Headphones,ChartNoAxesCombined,type LucideIcon} from 'lucide-react'
export function Money({cents}:{cents:number}){return <b>¥{(cents/100).toLocaleString('zh-CN',{minimumFractionDigits:2,maximumFractionDigits:2})}</b>}
export function Empty({icon:Icon,title,subtitle}:{icon:LucideIcon,title:string,subtitle:string}){return <div className="empty"><Icon/><b>{title}</b><small>{subtitle}</small></div>}
export function IconArt({index}:{index:number}){const I=[Package,Shirt,Lamp,BookOpen,Headphones][index%5];return <span className={'art c'+index%4}><I/></span>}
export function Stats({sales}:{sales:{count:number,total:number,products:{title:string,units:number,amount:number,product_id:number}[]}}){
 return <><div className="metrics sales"><div><small>净销售额</small><strong data-test="total"><Money cents={sales.total}/></strong></div><div><small>有效订单</small><strong data-test="paid">{sales.count}</strong></div></div>
 <section className="card"><div className="card-head"><h3>商品销量</h3><small>不含已取消订单</small></div>
 {sales.products.map(p=><div className="rank" key={p.product_id}><div className="flex"><span>{p.title} · {p.units} 件</span><Money cents={p.amount}/></div><div><i style={{width:p.units/sales.products[0].units*100+'%'}}/></div></div>)}
 {!sales.products.length&&<Empty icon={ChartNoAxesCombined} title="等待第一笔订单" subtitle="下单后将在此汇总销售额。"/>}</section></>
}
