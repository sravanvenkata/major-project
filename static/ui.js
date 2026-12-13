const get=id=>document.getElementById(id)
if(get('find')){
 const body=document.querySelector('tbody')
 function filter(){
 let count=0
 const key=get('sort').value.toLowerCase()
 const rows=[...body.rows].sort(({dataset:a},{dataset:b})=>key==='name'?a.name.localeCompare(b.name):a[key]-b[key])
 for(const row of rows){
 const d=row.dataset
 row.hidden=!(d.name+' #'+d.token).toLowerCase().includes(get('find').value.toLowerCase())||['hall','status'].some(k=>get(k).value&&get(k).value!==d[k])
 if(!row.hidden)count++
 body.append(row)
 }
 get('empty').hidden=count>0
 }
 for(const key of ['find','sort','hall','status'])get(key).oninput=filter
}
if(document.body.matches('.home,.journey,.doctor,.nurse'))setInterval(()=>{
 if(!document.querySelector('details[open],input:focus,select:focus')&&!['find','hall','status','sort'].some(k=>get(k)&&(get(k).selectedIndex>0||k==='find'&&get(k).value)))location.reload()
},30000)
document.addEventListener('submit',e=>{if(e.submitter)e.submitter.textContent='Working…'})
document.querySelectorAll('output').forEach(out=>{
 const f=out.form
 f.oninput=()=>{out.value='BMI '+(f.height.value&&f.weight.value?(f.weight.value/(f.height.value/100)**2).toFixed(1):'—')}
})
