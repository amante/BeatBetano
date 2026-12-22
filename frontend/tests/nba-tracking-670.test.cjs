const test = require("node:test");
const assert = require("node:assert/strict");
const fs = require("node:fs");
const vm = require("node:vm");
const path = require("node:path");
const script = fs.readFileSync(path.join(__dirname, "../nba-tracking-670.js"), "utf8");
class Node {
  constructor() {this.children=[];this.textContent="";this.hidden=true;}
  append(...children){this.children.push(...children);}
  replaceChildren(...children){this.children=children;}
}
const allText=n=>[n.textContent,...n.children.flatMap(allText)];
async function run(report,publication){
  const root=new Node();
  vm.runInNewContext(script,{
    document:{getElementById:()=>root,createElement:()=>new Node()},
    fetch:async url=>({ok:!!(url.includes("tracking")?report:publication),
      json:async()=>url.includes("tracking")?report:publication})
  });
  await new Promise(resolve=>setImmediate(resolve));
  return root;
}
test("missing packets show pending, never fake probability",async()=>{
  const root=await run(null,null);
  assert.equal(root.hidden,false);
  assert.match(allText(root).join(" "),/pendiente/);
});
test("renders frozen ML plus20 and paired metrics separately",async()=>{
  const m={n:1,brier:.25,log_loss:.7,reliability_bins:[]};
  const c={paired_games:1,base:m,candidate:m};
  const report={kind:"nba_forward_tracking_670_v1",cohort_games:1,settled_games:1,pending_games:0,
    verified_plus20_games:1,overall:{base_ml:m,sporting_vs_base:c,sporting_active_vs_base:c,joint_vs_base:c},
    by_chile_date:{},plus20:{home_plus20:m},calibration_min_training_games:100};
  const publication={tracking_issue_670:{issued_at_utc:"2026-12-22T15:00:00Z",
    games:[{home_team:"BOS",away_team:"NYK",base:.6,sporting:.58,
            joint:{home_ml:.51,home_plus20:.3,away_plus20:.2}}]}};
  const root=await run(report,publication);
  const text=allText(root).join(" ");
  for (const expect of ["60.0%","58.0%","51.0%","30.0%","20.0%","0.2500","no autorizado"])assert.ok(text.includes(expect),expect);
});
