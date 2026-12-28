import {test} from "node:test";
import assert from "node:assert/strict";
import {scoreAgreement, independentScore} from "../src/lib/scoreAgreement.ts";

test("identify copied outcomes and prefer recorded_pass to the old alias",()=>{
  const yes={recorded_pass:true,eval_score:1};
  const no={recorded_pass:false,production_success:true,eval_score:0};
  assert.equal(scoreAgreement([yes,no]),"identical");
  assert.equal(scoreAgreement([yes,{...no,eval_score:0.3}]),"comparable");
  assert.equal(scoreAgreement([yes,{...yes,eval_score:0.3}]),"constant");
  assert.equal(scoreAgreement([{}]),"incomplete");
  assert.equal(scoreAgreement([]),"empty");
});
test("zero correlation is measurable, absent evidence is not",()=>{
  assert.match(independentScore(4,0),/0\.00/);
  assert.match(independentScore(1,1),/two/);
  assert.match(independentScore(4,null),/vary/);
});
