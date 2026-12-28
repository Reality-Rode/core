import test from "node:test";
import assert from "node:assert/strict";
import {summarizeEfficiency as summarize, comparedCost} from "../src/lib/efficiency.ts";

const run = Object.freeze({baseline:false,status:"COMPLETED",cost:0.1,attempts:[1]});
const blocked = {...run,status:"BLOCKED",cost:0.05};
test("include failed costs and retries, exclude open runs and controls", () => {
  const rows=Object.freeze([run,{...run,cost:0.15,attempts:[1,2]},blocked,
    {...run,status:"RUNNING"},{...run,baseline:true}]);
  assert.deepEqual(summarize(rows),{closed:3,completed:2,firstAttempt:1,repeated:1,unknownAttempts:0,
    pricedClosed:3,matched:0,pricedMatches:0,costPerCompleted:0.15,costSaved:null,tokensSaved:null});
});
test("missing prices and attempts remain unknown, zero is measured",()=>{
  for(const rows of [[],[blocked],[run,{...blocked,cost:null}],[{...run,cost:NaN}]])
    assert.equal(summarize(rows).costPerCompleted,null);
  const result=summarize([{...run,cost:0,attempts:[]},{...run,cost:0,attempts:null}]);
  assert.equal(result.costPerCompleted,0);
  assert.equal(result.unknownAttempts,2);
  assert.equal(result.firstAttempt,0);
});
test("count a batch once, preserve signs and qualify partial comparisons",()=>{
  const batch={...run,batch_size:3,saved:65579,cost_saved:0.361048};
  const extra={...run,saved:14,cost_saved:-0.0265504};
  const summary=summarize([batch,extra,{...blocked,saved:20,cost_saved:8}]);
  assert.equal(summary.tokensSaved,65593);
  assert.equal(summary.matched,2);
  assert.equal(summary.costSaved.toFixed(4),"0.3345");
  assert.match(comparedCost(summarize([extra]).costSaved),/more/);
  assert.match(comparedCost(-0.000001),/more/);
  assert.match(comparedCost(0),/Same/);
  assert.equal(summarize([batch,{...extra,cost_saved:null}]).pricedMatches,1);
  assert.equal(summarize([{...extra,saved:null}]).costSaved,null);
});
