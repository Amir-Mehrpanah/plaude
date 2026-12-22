// Scripted replies of the fake API for the parity captures: a prompt `x:<name>` picks one.
// `blocks` answers the prompt, `then` the first tool result after it, `slow` streams the
// text over that many ms, `err` is an HTTP error status. FAKE_PROJ is the project directory;
// `x:feed` answers with the reply a scenario wrote to feed.json there.
import fs from 'node:fs';
const MD = ['# Heading one','','Some **bold text**, *italic*, `inline code`, ~~strike~~ and a [link](https://example.com/a).','','## Heading two','','- item one that is long enough to wrap around the edge of a normal terminal window because it has many many words in it indeed','- item two','  - nested item','','1. first','2. second','','> a quoted line','','| Name | Count |','|---|---:|','| alpha | 1 |','| beta **b** | 22 |','','```python','def f(x):','    # comment','    return "s" + str(x)','```','','---','','```diff','- old','+ new','```','','Wide: \u4f60\u597d\u4e16\u754c \ud83d\ude80 caf\u00e9. End.'].join('\n');
const P = process.env.FAKE_PROJ;
const T = (name,input)=>({type:'tool_use',id:'toolu_'+name+Date.now()+Math.random().toString(36).slice(2,6),name,input});
const lastText = (b,after) => { const t = textOf(b.messages.findLast(m=>m.role==='user'&&textOf(m.content).includes(after)).content); return t.slice(t.lastIndexOf(after)+after.length).split('\n')[0].trim(); };
// The plan file plan mode names to the model.
const planFile = b => (JSON.stringify(b).match(/\/[\w\/.-]*\/plans\/[\w-]+\.md/)||['/tmp/none.md'])[0];
const REPLIES = {
 md:()=>({blocks:[{type:'text',text:MD}]}),
 long:()=>({blocks:[{type:'text',text:Array.from({length:120},(_,i)=>'Line '+(i+1)+' of the long reply.').join('\n\n')}]}),
 stream:()=>({slow:12000,blocks:[{type:'text',text:Array.from({length:60},(_,i)=>'Stream line '+(i+1)+' alpha beta.').join('\n\n')}]}),
 feed:()=>JSON.parse(fs.readFileSync(P+'/feed.json','utf8')),
 think:()=>({blocks:[{type:'thinking',thinking:'Let me think about this carefully. First the inputs.',signature:'c2ln'},{type:'text',text:'Thought done.'}]}),
 bash:()=>({blocks:[T('Bash',{command:'seq 1 40',description:'Print numbers'})]}),
 bashfail:()=>({blocks:[T('Bash',{command:'ls /nonexistent-dir; exit 3',description:'List a missing directory'})]}),
 bashperm:()=>({blocks:[T('Bash',{command:'touch zz.txt && rm -f zz.txt',description:'Make and remove a file'})]}),
 bashwide:()=>({blocks:[T('Bash',{command:'touch '+'a'.repeat(100)+' '+'word '.repeat(20)+'; rm -rf IMPORTANT\n\techo second',description:'A long description '.repeat(8)+'END'})]}),
 // A prompt that comes 3.5 s into the turn, and one of 61 lines.
 bashlate:()=>({slow:3500,blocks:[{type:'text',text:'Working on it, wait a little.'},T('Bash',{command:'touch late.txt',description:'Late prompt'})]}),
 longcmd:()=>({blocks:[T('Bash',{command:Array.from({length:60},(_,i)=>'echo line-'+(i+1)).join('\n')+'\ntouch q1',description:'Many lines'})]}),
 askwide:()=>({blocks:[T('AskUserQuestion',{questions:[{question:'Which one of these '.repeat(6)+'?',header:'Pick',multiSelect:false,options:[{label:'First '+'choice '.repeat(16)+'END',description:'d'},{label:'Two',description:'e'}]}]})]}),
 bashlong:()=>({blocks:[T('Bash',{command:'sleep 25; echo finished',description:'Wait a while'})]}),
 edit:()=>({blocks:[T('Read',{file_path:P+'/a.py'})],then:[T('Edit',{file_path:P+'/a.py',old_string:'    return 2',new_string:'    x = 3\n    return x'})]}),
 write:()=>({blocks:[T('Write',{file_path:P+'/new.py',content:Array.from({length:20},(_,i)=>'v'+i+' = '+i).join('\n')+'\n'})]}),
 multi:()=>({blocks:[{type:'text',text:'Reading files.'},T('Read',{file_path:P+'/a.py'}),T('Read',{file_path:P+'/b.txt'}),T('Glob',{pattern:'*.py'}),T('Grep',{pattern:'def'})]}),
 todo:()=>({blocks:[T('TaskCreate',{subject:'First step',description:'d',activeForm:'Doing first step'}),T('TaskCreate',{subject:'Second step',description:'d',activeForm:'Doing second'})],then:[T('TaskUpdate',{taskId:'1',status:'in_progress'})]}),
 ask:()=>({blocks:[T('AskUserQuestion',{questions:[{question:'Which colour do you like?',header:'Colour',multiSelect:false,options:[{label:'Red',description:'A warm colour'},{label:'Blue',description:'A cool colour'}]},{question:'Which fruits?',header:'Fruits',multiSelect:true,options:[{label:'Apple',description:'Crisp'},{label:'Pear',description:'Soft'},{label:'Plum',description:'Tart'}]}]})]}),
 preview:()=>({blocks:[T('AskUserQuestion',{questions:[{question:'Which layout?',header:'Layout',multiSelect:false,options:[{label:'Left',description:'Sidebar left',preview:'+--+----+\n|S | M  |\n+--+----+'},{label:'Right',description:'Sidebar right',preview:'+----+--+\n| M  |S |\n+----+--+'}]}]})]}),
 askone:()=>({blocks:[T('AskUserQuestion',{questions:[{question:'Which colour do you like?',header:'Colour',multiSelect:false,options:[{label:'Red',description:'A warm colour'},{label:'Blue',description:'A cool colour'}]}]})]}),
 askmulti:()=>({blocks:[T('AskUserQuestion',{questions:[{question:'Which fruits?',header:'Fruits',multiSelect:true,options:[{label:'Apple',description:'Crisp'},{label:'Pear',description:'Soft'},{label:'Plum',description:'Tart'}]}]})]}),
 asklong:()=>({blocks:[T('AskUserQuestion',{questions:['First','Second one','Third choice','Fourth'].map((h,i)=>({question:h+': '+'which of these long alternatives fits the project best, given all that was said before? '.repeat(2).trim(),header:h,multiSelect:i===1,options:[1,2,3,4].map(n=>({label:'Alternative '+n+(n===2?' with a label that is itself so long that it has to be wrapped at the edge of the screen, once or more':''),description:'What alternative '+n+' means, told at such length that the text needs more than one row of the terminal to be read in full.'}))}))})]}),
 fetch:()=>({blocks:[T('WebFetch',{url:'https://example.com/',prompt:'what'})]}),
 plan:()=>({blocks:[T('ExitPlanMode',{plan:'# The plan\n\n1. Do **this**\n2. Do that'})]}),
 bg:()=>({blocks:[T('Bash',{command:'sleep 60',description:'Background sleep',run_in_background:true})]}),
 agent:()=>({blocks:[T('Agent',{description:'Quick look',prompt:'say hi',subagent_type:'general-purpose'})]}),
 err:()=>({err:400}),
 wf:()=>({blocks:[T('Workflow',{script:"export const meta = {name:'demo',description:'Demo flow',phases:[{title:'One'}]}\nphase('One')\nconst r = await agent('say hi',{label:'first'})\nconst q = await agent('x:mid',{label:'second'})\nreturn 'ok'"})]}),
 // Two phases, agents side by side, one label too many for the row: long enough to look at.
 wfbig:()=>({blocks:[T('Workflow',{script:"export const meta = {name:'big',description:'Survey the repo and report',phases:[{title:'Scan',detail:'look at each part'},{title:'Report'}]}\nphase('Scan')\nconst r = await parallel([()=>agent('x:mid',{label:'scan:a'}),()=>agent('x:slow20',{label:'scan:b'}),()=>agent('x:useread',{label:'scan:c'}),()=>agent('say hi',{label:'scan:d'})])\nlog('scanned '+r.length)\nphase('Report')\nconst q = await agent('x:mid',{label:'write report'})\nreturn {ok:true,parts:4}"})]}),
 wferr:()=>({blocks:[T('Workflow',{script:"export const meta = {name:'broken',description:'Flow that throws',phases:[{title:'One'},{title:'Two'}]}\nphase('One')\nconst r = await agent('say hi',{label:'first'})\nphase('Two')\nconst q = await agent('x:err',{label:'bad agent'})\nthrow new Error('the script gave up')"})]}),
 wfplain:()=>({blocks:[T('Workflow',{script:"export const meta = {name:'plain',description:'No phases here'}\nconst r = await agent('x:slow20')\nreturn r"})]}),
 // More agents than the panel shows, run through the queue; a prompt and a reply of many lines.
 wfmany:()=>({blocks:[T('Workflow',{script:"export const meta = {name:'many-agents',description:'Many agents at once, with a description that is long enough to need more than one line of a normal terminal window, or to be cut',phases:[{title:'Fan out to every module of the project'}]}\nphase('Fan out to every module of the project')\nconst r = await parallel(Array.from({length:24},(_,i)=>()=>agent(i%3?'x:mid':'x:usetools\\n\\nline two of the prompt\\nline three\\nline four\\nline five\\nline six\\nline seven\\nline eight',{label:'module number '+i+' of many',model:i%2?'sonnet':undefined})))\nreturn r.length"})]}),
 // "x:wfraw <script>": that script, with ¶ for a line break. "x:wfname <name>": a saved one.
 wfraw:(b)=>({blocks:[T('Workflow',{script:lastText(b,'x:wfraw ').replaceAll('¶','\n')})]}),
 wfname:(b)=>({blocks:[T('Workflow',{name:lastText(b,'x:wfname ')})]}),
 wfpath:(b)=>({blocks:[T('Workflow',{scriptPath:lastText(b,'x:wfpath ')})]}),
 wfargs:()=>({blocks:[T('Workflow',{script:"export const meta = {name:'args',description:'With input',phases:[{title:'One'}]}\nphase('One')\nconst r = await agent('x:slow20',{label:'first'})\nreturn args",args:{topic:"it's \"quoted\"",n:[1,2]}})]}),
 usetools:()=>({blocks:[T('Read',{file_path:P+'/a.py'}),T('Bash',{command:'echo one; echo two',description:'Echo'}),T('Glob',{pattern:'*.py'}),T('Grep',{pattern:'def'}),T('Read',{file_path:P+'/b.txt'})],then:[{type:'text',text:MD}]}),
 slow20:()=>({slow:20000,blocks:[{type:'text',text:'slow working '.repeat(20)}]}),
 useread:()=>({blocks:[T('Read',{file_path:P+'/a.py'})]}),
 plan2:(b)=>({blocks:[T('Write',{file_path:planFile(b),content:'# The plan\n\n1. Do **this**\n2. Do that\n'})],then:[T('ExitPlanMode',{})]}),
 // A plan longer than the screen, with a line to wrap, a table and code.
 planlong:(b)=>({blocks:[T('Write',{file_path:planFile(b),content:'# A long plan\n\nIntro '+'with many words '.repeat(12)+'end.\n\n| Name | Count |\n|---|---:|\n| a | 1 |\n\n```js\nconst x = 1;\n```\n\n'+Array.from({length:50},(_,i)=>(i+1)+'. Step number '+(i+1)).join('\n')+'\n'})],then:[T('ExitPlanMode',{})]}),
 // No plan file, and no plan in the input: only leaving plan mode is asked.
 planbare:()=>({blocks:[{type:'text',text:'Nothing to plan.'},T('ExitPlanMode',{})]}),
 planedit:(b)=>({blocks:[T('Read',{file_path:planFile(b)}),T('Edit',{file_path:planFile(b),old_string:'Do that',new_string:'Do the other'})]}),
 trio:()=>({blocks:[T('Agent',{description:'Fast one',prompt:'say hi',subagent_type:'general-purpose',run_in_background:true}),T('Agent',{description:'Failing one',prompt:'x:err',subagent_type:'general-purpose',run_in_background:true}),T('Agent',{description:'Slow one',prompt:'SLOW job',subagent_type:'general-purpose',run_in_background:true})]}),
 fast2:()=>({blocks:[T('Agent',{description:'Mid one',prompt:'x:mid',subagent_type:'general-purpose',run_in_background:true})]}),
 mid:()=>({slow:9000,blocks:[{type:'text',text:'mid working '.repeat(20)}]}),
};

const textOf = c => typeof c === 'string' ? c : c.filter(b => b.type === 'text').map(b => b.text).join('\n');
const keyIn = text => /x:(\w+)(?![\s\S]*x:\w)/.exec(text)?.[1]; // the last one named

// The scripted reply to this request, or null when no x:<name> prompt is being answered.
export function scripted(body, { text, toolResult }) {
  if (!body.tools?.length) return null;
  // The prompt that resumes a workflow (/workflows, p) names the call to make.
  const resume = !toolResult && body.tools.some(t => t.name === 'Workflow') && /Resume the \w+ workflow by calling: Workflow\(\{scriptPath: (['"])(.+?)\1, resumeFromRunId: (['"])(wf_[\w-]+)\3/.exec(text);
  if (resume) return { blocks: [T('Workflow', { scriptPath: resume[2], resumeFromRunId: resume[4] })] };
  const reply = key => Object.hasOwn(REPLIES, key) ? REPLIES[key](body) : null;
  if (!toolResult) return reply(keyIn(text));
  const users = body.messages.filter(m => m.role === 'user').reverse();
  const trips = users.findIndex(m => keyIn(textOf(m.content)));
  if (trips < 0) return null;
  const then = trips === 1 && reply(keyIn(textOf(users[trips].content)))?.then;
  return { blocks: then || [{ type: 'text', text: 'Done.' }] };
}
