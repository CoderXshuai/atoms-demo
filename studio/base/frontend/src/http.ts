// use the same API in a stand-alone deployment and the isolated workbench.
let auth=''
export function authorize(token:string){auth=token}
export async function api<T=any>(path:string,body?:unknown,method=body===undefined?'GET':'POST'):Promise<T>{
 const headers:Record<string,string>={'Content-Type':'application/json'}
 if(auth)headers.Authorization='Bearer '+auth
 const url='/api/'+path
 const request={method,headers,body:body===undefined?undefined:JSON.stringify(body)}
 const response=await fetch(url,request)
 const data=response.status===204?null:await response.json()
 if(!response.ok)throw Error(typeof data?.detail==='string'?data.detail:'输入不符合要求')
 return data
}
