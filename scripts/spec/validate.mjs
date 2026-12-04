// Dependency-free specification consistency checks. JSON is a YAML 1.2 subset.
import {readFileSync,readdirSync,existsSync} from 'node:fs';
import {execFileSync} from 'node:child_process';
import path from 'node:path';
import * as at from './paths.mjs';
// Logical names keep their pre-#504 form; locate() maps them to files.
const locate=p=>p==='roadmap.yaml'?at.roadmap:p==='roadmap.schema.json'?at.roadmapSchema
 :p.startsWith('ledger/')?path.join(at.ledger,p.slice(7))
 :p.startsWith('examples/')?path.join(at.examples,p.slice(9))
 :p.startsWith('scripts/')?path.join(at.scripts,p.slice(8))
 :p.startsWith('catalog/')||p.startsWith('fixtures/v1-05')?path.join(at.toolCatalog,p)
 :p==='feature-catalog.schema.json'?path.join(at.toolCatalog,'schemas',p)
 :p==='customization.schema.json'?path.join(at.workspaceCustomization,'schemas',p)
 :p==='log-event.schema.json'||p==='process-settings.schema.json'?path.join(at.settingsAndLogging,'schemas',p)
 :p.endsWith('.md')?path.join(at.docs,p):path.join(at.operationCore,'schemas',p);
const read=p=>readFileSync(locate(p),'utf8');
const json=p=>JSON.parse(read(p));
const assert=(v,m)=>{if(!v)throw Error(m);};
const docs=readdirSync(at.docs).filter(x=>x.endsWith('.md'));
const normative=docs.filter(x=>/^\d{2}-/.test(x)).map(read).join('\n');
const personaChapter=read('20-personas-and-user-stories.md');
const firstStory=personaChapter.indexOf('## Independent developer stories');
assert(firstStory>=0,'Missing user-story section');
const stories=personaChapter.slice(firstStory);
assert(!/\b(?:V1-\d{2}|currently implemented|when implemented|current Go preview|planned capabilities|today)\b/i.test(stories),
 'User stories must define target behavior, not implementation progress');
for(const section of ['Act as','Context','Task','Iterate Output','Netiquette'])
 assert(personaChapter.split(`**${section}:**`).length===5,`Each of four persona prompts needs ACTION section ${section}`);
assert(personaChapter.split('Persona system prompt:').length===5,'Each of four personas needs a reusable system prompt');
for(const section of ['Role','Organization','Tasks','Important Notes'])
 assert(personaChapter.split(`<${section}>`).length===5 && personaChapter.split(`</${section}>`).length===5,
  `Each of four persona system prompts needs ${section}`);
const criteria=new Set([...read('05-acceptance.md').matchAll(/^### (AC-[A-Z-]+) /gm)].map(x=>x[1]));
const featureIds=new Set([...read('05-acceptance.md').matchAll(/^\| (F\d{2}) \|/gm)].map(x=>x[1]));
const tracedIds=[...read('feature-trace.md').matchAll(/^\| (F\d{2}) \|/gm)].map(x=>x[1]);
assert(new Set(tracedIds).size===tracedIds.length,'Duplicate feature trace');
assert(featureIds.size===tracedIds.length && tracedIds.every(x=>featureIds.has(x)),'Feature trace coverage');
for(const m of normative.matchAll(/\bAC-[A-Z-]+\b/g))assert(criteria.has(m[0]),`Missing acceptance ${m[0]}`);
const defs=new Set([...normative.matchAll(/\*\*(R-[A-Z-]+):\*\*/g)].map(x=>x[1]));
for(const m of normative.matchAll(/\bR-[A-Z-]+\b/g))assert(defs.has(m[0]),`Missing requirement ${m[0]}`);
for(const id of defs)assert(read('06-delivery.md').includes(`| ${id} |`),`Missing trace ${id}`);
for(const file of ['configuration.json','commands.json','command-actions.json','command-arguments.json','runtime-assets.json']){
  const rows=json('ledger/'+file),ids=new Set();
  for(const r of rows){assert(!ids.has(r.id),`Duplicate ${r.id}`);ids.add(r.id);assert(criteria.has(r.acceptance),`No acceptance ${r.id}`);}
}
const census=json('ledger/census.json');
assert(json('ledger/configuration.json').length===census.config_fields,'Config census');
const addons=json('ledger/addons.json');
assert(addons.length===41 && addons.length===census.addon_recipes,'Addon census');
assert(addons.reduce((n,a)=>n+a.tools.length,0)===census.addon_tools,'Tool census');
assert(json('ledger/commands.json').length===census.cli_declarations,'Command census');
assert(json('ledger/command-actions.json').length===census.cli_actions,'Action census');
assert(json('ledger/command-arguments.json').length===census.cli_arguments,'Argument census');
for(const row of [...json('ledger/command-actions.json'),...json('ledger/command-arguments.json')])assert(row.target,'Unresolved command route '+row.id);
assert(json('ledger/runtime-assets.json').length===census.runtime_assets,'Asset census');
const roadmap=json('roadmap.yaml');
const roadmapSchema=json('roadmap.schema.json');
// Validate the declared, intentionally small schema vocabulary without an
// implicit online npm dependency. Unknown schema keywords fail closed.
function schemaCheck(value,schema,at='$',rootSchema=schema){
 const known=new Set(['$schema','$id','title','type','additionalProperties','required','properties','items','minItems','minLength','minimum','maximum','pattern','enum','const','uniqueItems','$defs','$ref','allOf','if','then']);
 for(const key of Object.keys(schema))assert(known.has(key),`Unsupported schema keyword ${key}`);
 if(schema.$ref){assert(schema.$ref.startsWith('#/$defs/'),'External schema reference');return schemaCheck(value,rootSchema.$defs[schema.$ref.slice(8)],at,rootSchema);}
 if(schema.type){const actual=Array.isArray(value)?'array':value===null?'null':Number.isInteger(value)?'integer':typeof value;assert(actual===schema.type,`${at}: expected ${schema.type}`);}
 if(schema.const!==undefined)assert(value===schema.const,`${at}: const`);
 if(schema.enum)assert(schema.enum.includes(value),`${at}: enum`);
 if(schema.minLength!==undefined)assert(value.length>=schema.minLength,`${at}: minLength`);
 if(schema.minimum!==undefined)assert(value>=schema.minimum,`${at}: minimum`);
 if(schema.maximum!==undefined)assert(value<=schema.maximum,`${at}: maximum`);
 if(schema.pattern)assert(new RegExp(schema.pattern).test(value),`${at}: pattern`);
 if(schema.minItems!==undefined)assert(value.length>=schema.minItems,`${at}: minItems`);
 if(schema.uniqueItems)assert(new Set(value.map(JSON.stringify)).size===value.length,`${at}: uniqueItems`);
 if(schema.required)for(const key of schema.required)assert(Object.hasOwn(value,key),`${at}: missing ${key}`);
 if(schema.properties){
  if(schema.additionalProperties===false)for(const key of Object.keys(value))assert(Object.hasOwn(schema.properties,key),`${at}: unknown ${key}`);
  else if(typeof schema.additionalProperties==='object')for(const key of Object.keys(value))if(!Object.hasOwn(schema.properties,key))schemaCheck(value[key],schema.additionalProperties,`${at}.${key}`,rootSchema);
  for(const [key,child] of Object.entries(schema.properties))if(Object.hasOwn(value,key))schemaCheck(value[key],child,`${at}.${key}`,rootSchema);
 }
 else if(typeof schema.additionalProperties==='object')for(const [key,child] of Object.entries(value))schemaCheck(child,schema.additionalProperties,`${at}.${key}`,rootSchema);
 if(schema.items)for(let i=0;i<value.length;i++)schemaCheck(value[i],schema.items,`${at}[${i}]`,rootSchema);
 if(schema.allOf)for(const rule of schema.allOf){
  const [key,condition]=Object.entries(rule.if.properties)[0];
  if(condition.const!==undefined ? value[key]===condition.const : condition.enum?.includes(value[key]))
   schemaCheck(value,rule.then,at,rootSchema);
 }
}
schemaCheck(roadmap,roadmapSchema);
const incompleteDone=structuredClone(roadmap);
const completedPhase=incompleteDone.groups.flatMap(group=>group.phases).find(phase=>phase.status==='done');
assert(completedPhase,'Missing completed roadmap fixture');
delete completedPhase.implementationCommit;
let rejectedIncompleteDone=false;
try{schemaCheck(incompleteDone,roadmapSchema);}catch{rejectedIncompleteDone=true;}
assert(rejectedIncompleteDone,'Roadmap schema accepted done without its verified commit');
const customizationSchema=json('customization.schema.json');
execFileSync(process.execPath,[locate('scripts/render-devcontainer-examples.mjs'),'--check'],{stdio:'pipe'});
const parseDocumentedExample=flavor=>JSON.parse(read(`examples/${flavor}/.devcontainer/devcontainer.json`)
 .split('\n').filter(line=>!line.trimStart().startsWith('//')).join('\n'));
assert(!Object.hasOwn(parseDocumentedExample('minimal'),'customizations'),
 'Minimal native example must not activate the optional aibox extension');
schemaCheck(parseDocumentedExample('customized').customizations.aibox,customizationSchema);
const processSettingsSchema=json('process-settings.schema.json');
const processSettingsExample={schemaVersion:'1',output:{format:'json',color:'never'},logging:{level:'info',format:'jsonl',rotationMiB:10,retentionFiles:7,retentionDays:7},execution:{timeoutSeconds:300},workspace:{theme:'gruvbox',mode:'dark',layout:'dev'}};
schemaCheck(processSettingsExample,processSettingsSchema);
for(const invalid of [
 {...processSettingsExample,logging:{level:'verbose'}},
 {...processSettingsExample,workspace:{layout:'unknown'}},
 {...processSettingsExample,output:{format:null}},
 {...processSettingsExample,logging:{rotationMiB:1025}},
 {...processSettingsExample,operatorPolicy:'/tmp/unsafe'}
]){let rejected=false;try{schemaCheck(invalid,processSettingsSchema);}catch{rejected=true;}assert(rejected,'Process settings negative fixture accepted');}
const customizationExample={schemaVersion:'1',workspace:{theme:'gruvbox',mode:'dark',layout:'dev',tmux:{status:{mode:'extended',refresh:{'interval-seconds':5}}}}};
schemaCheck(customizationExample,customizationSchema);
schemaCheck({schemaVersion:'1',workspace:processSettingsExample.workspace},customizationSchema);
for(const key of ['theme','mode','layout']){
 const values=processSettingsSchema.properties.workspace.properties[key].enum;
 if(values)for(const value of values)schemaCheck({schemaVersion:'1',workspace:{[key]:value}},customizationSchema);
}
for(const invalid of [
 {schemaVersion:'1',workspace:{theme:'unknown-palette'}},
 {schemaVersion:'1',workspace:{tmux:{unexpected:true}}},
 {schemaVersion:'1',workspace:{theme:null}},
 {schemaVersion:'1',workspace:{tmux:{status:{refresh:{'interval-seconds':-1}}}}}
]){
 let rejected=false;try{schemaCheck(invalid,customizationSchema);}catch{rejected=true;}
 assert(rejected,'Customization negative fixture accepted');
}
for(const row of json('ledger/configuration.json').filter(x=>x.path.startsWith('customization.'))){
 let current=customizationSchema.properties.workspace;
 for(const segment of row.path.slice(14).split('.')){
  const key=segment.replace(/\[\]$/,'');
  assert(current.properties?.[key],`Missing customization schema key ${row.path}`);
  current=current.properties[key];if(segment.endsWith('[]'))current=current.items;
 }
}
const featureCatalog=json('catalog/v1-05-features.json');
schemaCheck(featureCatalog,json('feature-catalog.schema.json'));
execFileSync('python3',[locate('scripts/validate-v1-05-catalog.py')],{stdio:'pipe'});
const logEventSchema=json('log-event.schema.json');
const logEventExample={schemaVersion:'aibox.log-event/v1',timestamp:'2026-09-26T12:00:00Z',severity:'info',event:'operation.started',component:'app',requestId:'example-1',sequence:0,fields:{scope:'operator'}};
schemaCheck(logEventExample,logEventSchema);
for(const invalid of [
 {...logEventExample,severity:'verbose'},
 {...logEventExample,requestId:''},
 {...logEventExample,sequence:-1},
 {...logEventExample,fields:{scope:123}},
 {...logEventExample,secret:'unsafe'}
]){let rejected=false;try{schemaCheck(invalid,logEventSchema);}catch{rejected=true;}assert(rejected,'Log event negative fixture accepted');}
// Full Draft 2020-12 metaschema, conditional/union and format validation is
// performed by validate-contracts.py using the maintained jsonschema library.
const phases=roadmap.groups.flatMap(x=>x.phases),ids=new Set(phases.map(x=>x.id));
assert(new Set(roadmap.groups.map(x=>x.id)).size===roadmap.groups.length,'Duplicate roadmap group');
assert(ids.size===phases.length,'Duplicate phase');
const demoIds=new Set(Object.keys(roadmap.demos));
const implementationIds=new Set(phases.filter(p=>!['V1-01','V1-02'].includes(p.id)).map(p=>p.id));
const operationNames=new Set(json('operation-request.schema.json').oneOf.map(branch=>branch.properties.operation.const));
assert(demoIds.size===implementationIds.size && [...implementationIds].every(id=>demoIds.has(id)),'Every V1-03+ phase needs exactly one demo contract');
for(const [id,demo] of Object.entries(roadmap.demos)){
 assert(implementationIds.has(id),`Unknown or foundation demo ${id}`);
 assert(/\baibox\b/.test(demo.run) && demo.expect.length>=16,`Demo ${id} must exercise aibox and state an observable outcome`);
 assert(demo.mcp?.tool && demo.mcp.expect.length>=16,`Demo ${id} must state an MCP tool and observable parity outcome`);
 assert(operationNames.has(demo.mcp.tool),`Demo ${id} references an undeclared MCP operation`);
}
const position=new Map(phases.map((p,i)=>[p.id,i]));
if(roadmap.currentFocus){
 assert(ids.has(roadmap.currentFocus),'Unknown current focus');
 assert(phases[position.get(roadmap.currentFocus)].status==='in_progress','Current focus must have active implementation');
}
for(const p of phases){
 assert(p.title && p.summary,'Missing roadmap fields');
 assert(p.docs && /\bbuild\b/i.test(p.docs),`Missing phase documentation/build deliverable ${p.id}`);
 assert(['idea','planned','in_progress','done','released','cancelled'].includes(p.status),'Unknown roadmap status');
 if(['done','released'].includes(p.status)){
  assert(/^[0-9a-f]{40}$/.test(p.implementationCommit??''),`Completed implementation needs its verified source commit ${p.id}`);
  assert(p.devNote && p.evidence?.length>0,`Completed implementation needs a note and evidence ${p.id}`);
 }
 for(const dep of p.dependencies??[]){
  assert(ids.has(dep),`Unknown dependency ${dep}`);
  assert(position.get(dep)<position.get(p.id),`Dependency ${dep} must precede ${p.id}`);
 }
 assert(p.spec?.length>0,`Missing spec references ${p.id}`);
 for(const ref of p.spec)assert(existsSync(path.join(at.repo,ref)),`Missing phase spec ${p.id}: ${ref}`);
 if(p.devNote)assert(existsSync(path.join(at.repo,p.devNote)),`Missing development note ${p.id}`);
 for(const ref of p.evidence??[])assert(existsSync(path.join(at.repo,ref)),`Missing evidence ${p.id}: ${ref}`);
 if(p.status==='in_progress')assert(p.devNote && p.evidence?.length>0,`Missing in-progress evidence ${p.id}`);
 if(p.status==='released')assert(p.release && p.devNote && existsSync(path.join(at.repo,p.devNote)),`Missing released evidence ${p.id}`);
}
const visited=new Set(),active=new Set();
const byId=new Map(phases.map(x=>[x.id,x]));
function visit(id){assert(!active.has(id),`Roadmap cycle at ${id}`);if(visited.has(id))return;active.add(id);for(const dep of byId.get(id).dependencies??[])visit(dep);active.delete(id);visited.add(id);}
for(const id of ids)visit(id);
function dependsOn(id,ancestor,seen=new Set()){
 if(seen.has(id))return false;
 seen.add(id);
 return (byId.get(id).dependencies??[]).some(dep=>dep===ancestor||dependsOn(dep,ancestor,seen));
}
assert(roadmap.groups[0].phases.some(p=>p.id==='V1-02'),'Shared documentation build must be a foundation phase');
for(const id of ids)if(!['V1-01','V1-02'].includes(id))
 assert(dependsOn(id,'V1-02'),`Phase ${id} can start before the shared documentation build`);
for(const id of ids)if(!['V1-01','V1-02','V1-03'].includes(id))
 assert(dependsOn(id,'V1-03'),`Phase ${id} can start before the first runnable Go executable`);
// Every local Markdown link, including linked source evidence ledgers.
for(const file of [...docs,'ledger/configuration.md','ledger/addons.md']){
 for(const m of read(file).matchAll(/\]\(([^)]+)\)/g)){
  const link=m[1];if(/^(https?:|#)/.test(link))continue;
  assert(existsSync(path.resolve(path.dirname(locate(file)),link.split('#')[0])),`Broken link ${file}: ${link}`);
 }
}
console.log(`Specification checks passed: ${defs.size} requirements, ${criteria.size} acceptance groups, ${phases.length} phases; ledger counts and local links consistent.`);
