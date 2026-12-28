const test=require("node:test"),assert=require("node:assert/strict"),fs=require("node:fs"),vm=require("node:vm"),path=require("node:path");
const script=fs.readFileSync(path.join(__dirname,"../tennis-tracking-682.js"),"utf8");
class Node {
  constructor(){this.children=[];this.textContent="";this.style={};this.value="2027-01-03";}
  append(...x){this.children.push(...x);}
  replaceChildren(...x){this.children=x;}
  addEventListener(){}
}
const allText=n=>[n.textContent,...n.children.flatMap(allText)].join(" ");
async function run(report,sport="tennis"){
  const root=new Node(),date=new Node();let fetched=0;
  vm.runInNewContext(script,{URLSearchParams,location:{search:"?sport="+sport},
    document:{getElementById:id=>id==="daily-date"?date:root,createElement:()=>new Node(),addEventListener(){}},
    fetch:async()=>{fetched++;return {ok:!!report,json:async()=>report};}});
  await new Promise(resolve=>setImmediate(resolve));return {text:allText(root),fetched};
}
test("isolated to tennis route",async()=>{
  assert.equal((await run(null,"nba")).fetched,0);
});
test("unpublished does not display fake forecasts",async()=>{
  const r=await run(null);assert.match(r.text,/pendiente de publicación/);
});
test("paired and missing probability are distinct, date is rendered",async()=>{
  const m={n:1,brier:.16,log_loss:.5,accuracy:1,reliability_bins:[]};
  const c={n:1,base:m,candidate:m,delta_brier:0,delta_log_loss:0};
  const a={games:1,settled:1,settlement_counts:{settled:1},full_integrated_n:0,base:m,paired:{integrated_available:c}};
  const data={kind:"tennis_prospective_tracking_682_v1",archive_present:true,tours:{ATP:a,WTA:a},errors:[],
    by_chile_date:{"2027-01-03":{ATP:a,WTA:a}},games:[{tour:"ATP",chile_date:"2027-01-03",players:["Alpha","Beta"],
      base:.6,probabilities:{base_calibrated:null,integrated_available:.7},shadow_status:"partial_integrated_core_only",settlement_status:"settled",y:1}]};
  const r=await run(data);
  for(const s of ["Alpha / Beta","60.0% / 40.0%","70.0% / 30.0%","—","Ganó Alpha","0.1600","CTL técnico"])assert.ok(r.text.includes(s),s);
});
