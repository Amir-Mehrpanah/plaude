// Scripted replies of the fake API for the parity captures: a prompt `x:<name>` picks one.
// `blocks` answers the prompt, `then` the first tool result after it, `slow` streams the
// text over that many ms, `err` is an HTTP error status. FAKE_PROJ is the project directory.
const MD = ['# Heading one','','Some **bold text**, *italic*, `inline code`, ~~strike~~ and a [link](https://example.com/a).','','## Heading two','','- item one that is long enough to wrap around the edge of a normal terminal window because it has many many words in it indeed','- item two','  - nested item','','1. first','2. second','','> a quoted line','','| Name | Count |','|---|---:|','| alpha | 1 |','| beta **b** | 22 |','','```python','def f(x):','    # comment','    return "s" + str(x)','```','','---','','```diff','- old','+ new','```','','Wide: \u4f60\u597d\u4e16\u754c \ud83d\ude80 caf\u00e9. End.'].join('\n');
const P = process.env.FAKE_PROJ;
const T = (name,input)=>({type:'tool_use',id:'toolu_'+name+Date.now()+Math.random().toString(36).slice(2,6),name,input});
const REPLIES = {
 md:()=>({blocks:[{type:'text',text:MD}]}),
 long:()=>({blocks:[{type:'text',text:Array.from({length:120},(_,i)=>'Line '+(i+1)+' of the long reply.').join('\n\n')}]}),
 stream:()=>({slow:12000,blocks:[{type:'text',text:Array.from({length:60},(_,i)=>'Stream line '+(i+1)+' alpha beta.').join('\n\n')}]}),
 think:()=>({blocks:[{type:'thinking',thinking:'Let me think about this carefully. First the inputs.',signature:'c2ln'},{type:'text',text:'Thought done.'}]}),
 bash:()=>({blocks:[T('Bash',{command:'seq 1 40',description:'Print numbers'})]}),
 bashfail:()=>({blocks:[T('Bash',{command:'ls /nonexistent-dir; exit 3',description:'List a missing directory'})]}),
 bashperm:()=>({blocks:[T('Bash',{command:'touch zz.txt && rm -f zz.txt',description:'Make and remove a file'})]}),
 bashwide:()=>({blocks:[T('Bash',{command:'touch '+'a'.repeat(100)+' '+'word '.repeat(20)+'; rm -rf IMPORTANT\n\techo second',description:'A long description '.repeat(8)+'END'})]}),
 askwide:()=>({blocks:[T('AskUserQuestion',{questions:[{question:'Which one of these '.repeat(6)+'?',header:'Pick',multiSelect:false,options:[{label:'First '+'choice '.repeat(16)+'END',description:'d'},{label:'Two',description:'e'}]}]})]}),
 bashlong:()=>({blocks:[T('Bash',{command:'sleep 25; echo finished',description:'Wait a while'})]}),
 edit:()=>({blocks:[T('Read',{file_path:P+'/a.py'})],then:[T('Edit',{file_path:P+'/a.py',old_string:'    return 2',new_string:'    x = 3\n    return x'})]}),
 write:()=>({blocks:[T('Write',{file_path:P+'/new.py',content:Array.from({length:20},(_,i)=>'v'+i+' = '+i).join('\n')+'\n'})]}),
 multi:()=>({blocks:[{type:'text',text:'Reading files.'},T('Read',{file_path:P+'/a.py'}),T('Read',{file_path:P+'/b.txt'}),T('Glob',{pattern:'*.py'}),T('Grep',{pattern:'def'})]}),
 todo:()=>({blocks:[T('TaskCreate',{subject:'First step',description:'d',activeForm:'Doing first step'}),T('TaskCreate',{subject:'Second step',description:'d',activeForm:'Doing second'})],then:[T('TaskUpdate',{taskId:'1',status:'in_progress'})]}),
 ask:()=>({blocks:[T('AskUserQuestion',{questions:[{question:'Which colour do you like?',header:'Colour',multiSelect:false,options:[{label:'Red',description:'A warm colour'},{label:'Blue',description:'A cool colour'}]},{question:'Which fruits?',header:'Fruits',multiSelect:true,options:[{label:'Apple',description:'Crisp'},{label:'Pear',description:'Soft'},{label:'Plum',description:'Tart'}]}]})]}),
 preview:()=>({blocks:[T('AskUserQuestion',{questions:[{question:'Which layout?',header:'Layout',multiSelect:false,options:[{label:'Left',description:'Sidebar left',preview:'+--+----+\n|S | M  |\n+--+----+'},{label:'Right',description:'Sidebar right',preview:'+----+--+\n| M  |S |\n+----+--+'}]}]})]}),
 fetch:()=>({blocks:[T('WebFetch',{url:'https://example.com/',prompt:'what'})]}),
 plan:()=>({blocks:[T('ExitPlanMode',{plan:'# The plan\n\n1. Do **this**\n2. Do that'})]}),
 bg:()=>({blocks:[T('Bash',{command:'sleep 60',description:'Background sleep',run_in_background:true})]}),
 agent:()=>({blocks:[T('Agent',{description:'Quick look',prompt:'say hi',subagent_type:'general-purpose'})]}),
 err:()=>({err:400}),
 wf:()=>({blocks:[T('Workflow',{script:"export const meta = {name:'demo',description:'Demo flow',phases:[{title:'One'}]}\nphase('One')\nconst r = await agent('say hi',{label:'first'})\nconst q = await agent('x:mid',{label:'second'})\nreturn 'ok'"})]}),
 plan2:(b)=>({blocks:[T('Write',{file_path:((JSON.stringify(b)||'').match(/\/[\w\/.-]*\/plans\/[\w-]+\.md/)||['/tmp/none.md'])[0],content:'# The plan\n\n1. Do **this**\n2. Do that\n'})],then:[T('ExitPlanMode',{})]}),
 trio:()=>({blocks:[T('Agent',{description:'Fast one',prompt:'say hi',subagent_type:'general-purpose',run_in_background:true}),T('Agent',{description:'Failing one',prompt:'x:err',subagent_type:'general-purpose',run_in_background:true}),T('Agent',{description:'Slow one',prompt:'SLOW job',subagent_type:'general-purpose',run_in_background:true})]}),
 fast2:()=>({blocks:[T('Agent',{description:'Mid one',prompt:'x:mid',subagent_type:'general-purpose',run_in_background:true})]}),
 mid:()=>({slow:9000,blocks:[{type:'text',text:'mid working '.repeat(20)}]}),
};

const textOf = c => typeof c === 'string' ? c : c.filter(b => b.type === 'text').map(b => b.text).join('\n');
const keyIn = text => /x:(\w+)(?![\s\S]*x:\w)/.exec(text)?.[1]; // the last one named

// The scripted reply to this request, or null when no x:<name> prompt is being answered.
export function scripted(body, { text, toolResult }) {
  if (!body.tools?.length) return null;
  const reply = key => Object.hasOwn(REPLIES, key) ? REPLIES[key](body) : null;
  if (!toolResult) return reply(keyIn(text));
  const users = body.messages.filter(m => m.role === 'user').reverse();
  const trips = users.findIndex(m => keyIn(textOf(m.content)));
  if (trips < 0) return null;
  const then = trips === 1 && reply(keyIn(textOf(users[trips].content)))?.then;
  return { blocks: then || [{ type: 'text', text: 'Done.' }] };
}
