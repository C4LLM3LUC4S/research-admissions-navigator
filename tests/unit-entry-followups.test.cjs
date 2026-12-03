'use strict';
const {assertProgrammeHistory,assertProgrammeListHistory}=require('./helpers/catalog-history.cjs');
const test=require('node:test'),assert=require('node:assert/strict'),fs=require('node:fs'),path=require('node:path');
const read=p=>JSON.parse(fs.readFileSync(path.join(__dirname,'..',p),'utf8'));
test('later unit reads retain all original structure, policies, people, and source receipts',()=>{
 const latest=read('data/catalog.json'),c=read('data/snapshots/ff5bacb8ebe0797ff06ed33e5b219381639cdd314acd20a934091fd2468815da.json'),old=read('data/snapshots/a56e59194019b4005c46cc64d18f9e14aac964ab30cb76015da612eceb525785.json'),p=read('data/research/unit-entry-followups-20261104.json');
 const expectedFollowups=structuredClone(c.academicEntryFollowups);
 const mse=read('data/research/hku-mse-staff-directory-20261118.json');
 const staff=expectedFollowups.find(row=>row.url===mse.rootUrl).nextEntries.find(row=>row.url===mse.directory.url);
 Object.assign(staff,{bodyStatus:'body_read',sourceIds:mse.directory.sourceIds,directoryId:mse.directory.id});
 const business=read('data/research/hkust-business-department-entrances-20261203.json');
 const history=expectedFollowups.findIndex(row=>row.url==='https://isom.hkust.edu.hk/');
 const current=business.followups.find(row=>row.url===expectedFollowups[history].url);
 expectedFollowups[history]={...current,priorReadAttempt:expectedFollowups[history]};
 assert.deepEqual(latest.academicEntryFollowups.slice(0,c.academicEntryFollowups.length),expectedFollowups);
 for(const k of ['academicCoverage','academicEntryProgress','faculty','directories','funding'])assert.deepEqual(c[k],old[k]);assertProgrammeListHistory(c.programs,old.programs);
 assert.deepEqual(c.sources.slice(0,old.sources.length),old.sources);assert.deepEqual(c.sources.slice(old.sources.length,old.sources.length+7),p.sources);assert.deepEqual(c.academicEntryFollowups,p.entries);
 assert.equal(p.sources.length,7);assert.equal(p.entries.length,8);const fail=p.entries.find(e=>e.bodyStatus==='read_failed');assert.equal(fail.url,'https://isom.hkust.edu.hk/');assert.equal(fail.bodySha256,undefined);assert.deepEqual(fail.sourceIds,[]);
 for(const r of p.entries){assert.equal(r.organizationComplete,false);assert.equal(r.facultyComplete,false);const routes=r.nextEntries||[];assert.equal(new Set(routes.map(e=>e.label)).size,routes.length);for(const e of routes)assert.equal(e.bodyStatus,'not_read');}
 const sbme=p.entries.find(e=>e.url==='https://sbme.hku.hk/');assert.match(sbme.summary,/BEng及本科招生/);assert.match(sbme.summary,/不能据此生成MPhil\/PhD/);
});
