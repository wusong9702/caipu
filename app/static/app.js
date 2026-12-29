const state={data:{recipes:[],materials:[],pantry:[],favorites:[],mealplan:[],feedback:[],improvements:[]},view:"recipes",cuisine:"全部",category:"全部",difficulty:"全部",sort:"default",search:"",materialSearch:"",materialCategory:"全部",scale:1,csrf:"",forcePassword:false};
const $=s=>document.querySelector(s);
const $$=s=>Array.from(document.querySelectorAll(s));
const esc=v=>String(v??"").replace(/[&<>"']/g,c=>({"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;","'":"&#39;"}[c]));
const fmt=n=>{const v=Number(n);return Number.isInteger(v)?String(v):v.toFixed(1).replace(/\.0$/,"")};
const mealOrder={"早餐":1,"午餐":2,"晚餐":3,"加餐":4};

async function api(path,options={}){
  const headers=Object.assign({},options.headers||{});
  if(options.body&&typeof options.body!=="string"){headers["Content-Type"]="application/json";options.body=JSON.stringify(options.body)}
  if(options.method&&options.method!=="GET"&&state.csrf)headers["X-CSRF-Token"]=state.csrf;
  const res=await fetch("/api/"+path,Object.assign({},options,{headers}));
  const data=await res.json().catch(()=>({}));
  if(!res.ok){const err=new Error(data.error||"请求失败");err.status=res.status;throw err}
  return data;
}

function toast(message){const el=$("#toast");el.textContent=message;el.classList.add("show");clearTimeout(toast.timer);toast.timer=setTimeout(()=>el.classList.remove("show"),2400)}
function requireLogin(){if(!state.data.user){openLogin();return false}return true}
function openModal(html){$("#modalContent").innerHTML=html;$("#modal").classList.add("open");$("#modal").setAttribute("aria-hidden","false");document.body.style.overflow="hidden"}
function closeModal(){if(state.forcePassword)return;$("#modal").classList.remove("open");$("#modal").setAttribute("aria-hidden","true");document.body.style.overflow=""}
function showView(view){state.view=view;$$(".view").forEach(v=>v.classList.toggle("active",v.id==="view-"+view));$$(".nav-btn").forEach(b=>b.classList.toggle("active",b.dataset.view===view));if(view==="favorites")renderFavorites();window.scrollTo({top:0,behavior:"smooth"})}

async function loadData(){
  try{
    const data=await api("bootstrap");
    state.data=data;state.csrf=data.user?.csrf_token||"";
    $("#statRecipes").textContent=data.recipes.length;$("#statMaterials").textContent=data.materials.length;$("#statPantry").textContent=data.pantry.length;
    $("#loginBtn").hidden=!!data.user;$("#userBtn").hidden=!data.user;$("#exportBtn").hidden=!data.user;
    if(data.user)$("#userName").textContent=data.user.username;
    populateFilters();renderAll();
    if(data.user?.must_change_password)openPassword(true);
  }catch(e){toast(e.message||"数据加载失败");console.error(e)}
}

function unique(values){return Array.from(new Set(values.filter(Boolean)))}
function populateFilters(){
  const categories=unique(state.data.recipes.map(r=>r.category));
  $("#categoryFilter").innerHTML='<option value="全部">全部类型</option>'+categories.map(v=>`<option value="${esc(v)}">${esc(v)}</option>`).join("");
  const cuisines=["全部",...unique(state.data.recipes.map(r=>r.cuisine))];
  $("#cuisineChips").innerHTML=cuisines.map(v=>`<button class="chip${state.cuisine===v?" active":""}" data-cuisine="${esc(v)}">${esc(v)}</button>`).join("");
  const matCats=unique(state.data.materials.map(m=>m.category));
  $("#materialCategory").innerHTML='<option value="全部">全部分类</option>'+matCats.map(v=>`<option value="${esc(v)}">${esc(v)}</option>`).join("");
}

function normalizeName(name){
  let n=String(name||"").toLowerCase().replace(/[\s（）()·、]/g,"");
  const aliases=[["西红柿","番茄"],["洋番茄","番茄"],["圣女果","小番茄"],["马铃薯","土豆"],["鸡翅中","鸡翅"],["鸡翅膀","鸡翅"],["五花肉","猪肉"],["猪里脊","里脊"],["里脊肉","里脊"],["鸡蛋","蛋"],["鸭蛋","蛋"],["豆腐皮","豆皮"],["西兰花","绿花菜"],["花菜","菜花"],["包菜","卷心菜"],["圆白菜","卷心菜"],["小葱","葱"],["香葱","葱"],["大葱","葱"],["姜末","姜"],["姜片","姜"],["蒜末","蒜"],["蒜片","蒜"],["小米椒","辣椒"],["干辣椒","辣椒"],["青椒","辣椒"],["红椒","辣椒"]];
  for(const [a,b] of aliases)n=n.split(a).join(b);
  return n;
}
function ingredientMatches(ingredient,pantry){
  const a=normalizeName(ingredient);if(!a)return false;
  return pantry.some(p=>{const b=normalizeName(p.name);return b&&(a.includes(b)||b.includes(a))});
}
function matchInfo(recipe){
  const items=(recipe.ingredients||[]).flatMap(g=>g.items||[]).filter(i=>i.name&&(Number(i.qty)>0||!["少许","适量"].includes(i.unit)));
  const hit=items.filter(i=>ingredientMatches(i.name,state.data.pantry)).length;
  return {hit,total:items.length,ratio:items.length?hit/items.length:0};
}
function minutes(duration){const m=String(duration||"").match(/\d+/);return m?Number(m[0]):999}

function filteredRecipes(){
  const q=state.search.trim().toLowerCase();
  let list=state.data.recipes.filter(r=>{
    if(state.cuisine!=="全部"&&r.cuisine!==state.cuisine)return false;
    if(state.category!=="全部"&&r.category!==state.category)return false;
    if(state.difficulty!=="全部"&&r.difficulty!==state.difficulty)return false;
    if(q){const hay=[r.name,r.cuisine,r.category,r.scene,r.description,...(r.ingredients||[]).flatMap(g=>(g.items||[]).map(i=>i.name))].join(" ").toLowerCase();if(!hay.includes(q))return false}
    return true;
  });
  if(state.sort==="match")list.sort((a,b)=>matchInfo(b).ratio-matchInfo(a).ratio);
  else if(state.sort==="time")list.sort((a,b)=>minutes(a.duration)-minutes(b.duration));
  else if(state.sort==="name")list.sort((a,b)=>a.name.localeCompare(b.name,"zh-CN"));
  return list;
}

function recipeCard(r){
  const fav=state.data.favorites.some(f=>f.recipe_id===r.id);const m=matchInfo(r);const fb=r.feedback||{up:0,down:0,total:0};
  return `<article class="recipe-card"><div class="card-meta"><span>${esc(r.cuisine)} · ${esc(r.category)}</span><span>${esc(r.duration)}</span></div><h3>${esc(r.name)}</h3><div class="recipe-id">${esc(r.id)}</div><p class="desc">${esc(r.description)}</p><div class="tags"><span class="tag">${esc(r.difficulty)}</span><span class="tag">${esc((r.meals||[]).join(" · "))}</span><span class="tag">${esc(r.scene)}</span>${r.visibility==="private"?'<span class="tag">私有</span>':""}<span class="tag">赞 ${fb.up} · 踩 ${fb.down}</span></div><div class="match"><span>现有食材匹配</span><b>${m.hit}/${m.total} 样 · ${Math.round(m.ratio*100)}%</b></div><div class="card-actions"><button class="btn small${fav?" primary":""}" data-action="favorite" data-id="${esc(r.id)}">${fav?"已收藏":"收藏"}</button><button class="btn small" data-action="plan" data-id="${esc(r.id)}">加入三餐</button><button class="btn small primary" data-action="recipe" data-id="${esc(r.id)}">看做法</button></div></article>`;
}
function renderRecipes(){
  const list=filteredRecipes();$("#recipeGrid").innerHTML=list.map(recipeCard).join("");$("#recipeCount").textContent=`${list.length} 道`;$("#recipeEmpty").hidden=list.length>0;
}
function renderFavorites(){
  const ids=new Set(state.data.favorites.map(f=>f.recipe_id));const list=state.data.recipes.filter(r=>ids.has(r.id));
  $("#favoriteGrid").innerHTML=list.map(recipeCard).join("");$("#favoriteCount").textContent=`${list.length} 道`;$("#favoriteEmpty").hidden=list.length>0;
}
function renderMaterials(){
  const q=state.materialSearch.trim().toLowerCase();const list=state.data.materials.filter(m=>(state.materialCategory==="全部"||m.category===state.materialCategory)&&(!q||[m.name,m.category,m.form,m.storage].join(" ").toLowerCase().includes(q)));
  $("#materialGrid").innerHTML=list.map(m=>`<article class="material-card"><h3>${esc(m.name)}</h3><p>${esc(m.category)} · ${esc(m.form)}</p><p>${esc(m.storage)}</p>${m.staple?'<span class="staple">常备食材</span>':""}${m.visibility==="private"?'<span class="tag">私有</span>':""}</article>`).join("");$("#materialCount").textContent=`${list.length} 种`;
}
function renderPantry(){
  const list=[...state.data.pantry].sort((a,b)=>a.name.localeCompare(b.name,"zh-CN"));$("#pantryCount").textContent=`${list.length} 样`;
  $("#pantryList").innerHTML=list.length?list.map(p=>`<div class="pantry-row"><div><b>${esc(p.name)}</b><div class="muted">${esc(p.category)} · ${esc(p.updated_at||"")}</div></div><div><b>${fmt(p.qty)}</b> ${esc(p.unit)}</div><div class="muted">${p.expiry?"保质期 "+esc(p.expiry):"未填保质期"}</div><div class="muted">${esc(p.note||"")}</div><div></div><button class="btn small danger" data-action="delete-pantry" data-id="${p.id}">删除</button></div>`).join(""):'<div class="empty">冰箱还是空的，先添加几样现有食材吧。</div>';
}
function renderPlan(){
  const groups={};state.data.mealplan.forEach(p=>{(groups[p.date]||=[]).push(p)});const dates=Object.keys(groups).sort();
  $("#planCount").textContent=`${state.data.mealplan.length} 餐`;
  $("#planList").innerHTML=dates.length?dates.map(d=>`<section class="plan-day"><h3>${esc(d)}</h3>${groups[d].sort((a,b)=>(mealOrder[a.meal]||9)-(mealOrder[b.meal]||9)).map(p=>`<div class="plan-item"><span class="plan-meal">${esc(p.meal)}</span><div class="grow"><b>${esc(p.name)}</b><small>${fmt(p.servings)} 人份 ${p.note?"· "+esc(p.note):""}</small></div><button class="btn small" data-action="recipe" data-id="${esc(p.recipe_id)}">看做法</button><button class="btn small danger" data-action="delete-plan" data-id="${p.id}">移除</button></div>`).join("")}</section>`).join(""):'<div class="empty">还没有安排三餐。打开任意菜谱，点击“加入三餐”即可。</div>';
}
function renderAll(){renderRecipes();renderFavorites();renderMaterials();renderPantry();renderPlan()}

function ingredientHtml(recipe){
  return (recipe.ingredients||[]).map(g=>`<div class="ing-group"><h4>${esc(g.group)}</h4><ul class="ing-list">${(g.items||[]).map(i=>`<li><span>${esc(i.name)}${i.note?` <small>${esc(i.note)}</small>`:""}</span><span class="amount">${Number(i.qty)>0?fmt(i.qty*state.scale)+" "+esc(i.unit):esc(i.unit)}</span></li>`).join("")}</ul></div>`).join("");
}
function openRecipe(id){
  const r=state.data.recipes.find(x=>x.id===id);if(!r)return;state.scale=1;const fav=state.data.favorites.some(f=>f.recipe_id===id);const fb=r.feedback||{up:0,down:0,total:0};
  const improvements=(r.improvements||[]).map(i=>`<div class="improvement"><h4>${esc(i.title)} ${i.visibility==="private"?'<span class="tag">私有</span>':""}</h4><p>食材：${esc(i.ingredient_changes||"无")}</p><p>步骤/火候：${esc(i.step_changes||"无")}</p><p>口感：${esc(i.taste||"无")} · ${esc(i.improved_on)}</p></div>`).join("");
  openModal(`<h2 id="modalTitle">${esc(r.name)}</h2><div class="modal-sub">${esc(r.cuisine)} · ${esc(r.category)} · ${esc(r.duration)} · 原方 ${fmt(r.servings)} 人份</div><div class="modal-actions"><select id="modalScale"><option value="1">1 倍用量</option><option value="1.5">1.5 倍用量</option><option value="2">2 倍用量</option></select><button class="btn${fav?" primary":""}" data-action="favorite" data-id="${esc(r.id)}">${fav?"已收藏":"收藏"}</button><button class="btn primary" data-action="plan" data-id="${esc(r.id)}">加入三餐</button><button class="btn" data-action="print">打印菜谱</button></div><div class="feedback-bar"><b>做完评价</b><button class="btn small" data-action="rate" data-id="${esc(r.id)}" data-rating="up">点赞 ${fb.up}</button><button class="btn small" data-action="rate" data-id="${esc(r.id)}" data-rating="down">点踩 ${fb.down}</button><span class="muted">共 ${fb.total} 次评价</span><span class="spacer"></span><button class="btn small" data-action="improve" data-id="${esc(r.id)}">记录改良</button></div><div class="modal-columns"><div>${ingredientHtml(r)}<div class="tip"><b>成败关键：</b>${esc(r.tips)}</div></div><div><ol class="steps">${(r.steps||[]).map(s=>`<li><strong>${esc(s.t)}</strong>${esc(s.d)}</li>`).join("")}</ol></div></div><h3 style="margin-top:26px;font-family:serif">改良记录</h3>${improvements||'<p class="muted">还没有改良记录。做过之后可以把调整经验留在这里。</p>'}`);
  $("#modalScale").onchange=e=>{state.scale=Number(e.target.value);openRecipe(id)};
}

function openLogin(){
  openModal(`<div class="login-box"><h2 id="modalTitle">登录八方食单</h2><p class="muted" style="text-align:center">收藏、三餐、库存、评价和改良需要登录后保存。</p><form id="loginForm"><label>账号<input name="username" autocomplete="username" required></label><label>密码<input name="password" type="password" autocomplete="current-password" required></label><button class="btn primary" type="submit">登录</button></form></div>`);
  $("#loginForm").onsubmit=async e=>{e.preventDefault();const f=new FormData(e.target);try{const r=await api("login",{method:"POST",body:{username:f.get("username"),password:f.get("password")}});state.csrf=r.csrf_token;closeModal();toast("登录成功");await loadData()}catch(err){toast(err.message)}};
}
function openAccount(){
  openModal(`<h2 id="modalTitle">账户与数据</h2><div class="modal-sub">当前账号：${esc(state.data.user.username)}</div><div class="account-actions"><button class="btn" data-action="export">导出我的数据备份</button><button class="btn" data-action="password">修改密码</button><button class="btn danger" data-action="logout">退出登录</button></div><p class="muted" style="margin-top:18px">备份只包含当前账号的数据及可访问的公共内容，不包含其他用户的私有数据。</p>`);
}
function openPassword(force=false){
  state.forcePassword=force;
  openModal(`<h2 id="modalTitle">${force?"首次登录，请修改初始密码":"修改密码"}</h2><form id="passwordForm" class="form-grid"><label class="full">原密码<input name="old_password" type="password" required></label><label class="full">新密码（至少 8 位）<input name="new_password" type="password" minlength="8" required></label><div class="form-actions full">${force?"":'<button class="btn" type="button" data-close>取消</button>'}<button class="btn primary" type="submit">保存</button></div></form>`);
  $("#passwordForm").onsubmit=async e=>{e.preventDefault();const f=new FormData(e.target);try{await api("change-password",{method:"POST",body:{old_password:f.get("old_password"),new_password:f.get("new_password")}});state.forcePassword=false;closeModal();toast("密码已修改");await loadData()}catch(err){toast(err.message)}};
}
function openPlan(id){
  if(!requireLogin())return;const r=state.data.recipes.find(x=>x.id===id);if(!r)return;const d=$("#planDate").value||new Date().toISOString().slice(0,10);
  openModal(`<h2 id="modalTitle">加入三餐</h2><div class="modal-sub">${esc(r.name)}</div><form id="planForm" class="form-grid"><label>日期<input name="date" type="date" value="${esc(d)}" required></label><label>餐次<select name="meal"><option>早餐</option><option selected>午餐</option><option>晚餐</option><option>加餐</option></select></label><label>人数<input name="servings" type="number" min="1" value="${fmt(r.servings)}"></label><label>备注<input name="note" placeholder="例如：少辣、给宝宝做"></label><div class="form-actions full"><button class="btn" type="button" data-close>取消</button><button class="btn primary" type="submit">加入计划</button></div></form>`);
  $("#planForm").onsubmit=async e=>{e.preventDefault();const f=new FormData(e.target);try{await api("mealplan",{method:"POST",body:{recipe_id:id,date:f.get("date"),meal:f.get("meal"),servings:f.get("servings"),note:f.get("note")}});closeModal();toast("已加入三餐");await loadData()}catch(err){toast(err.message)}};
}
function openQuickPlan(){
  if(!requireLogin())return;const d=$("#planDate").value||new Date().toISOString().slice(0,10);const meal=$("#planMeal").value;
  openModal(`<h2 id="modalTitle">安排 ${esc(d)} ${esc(meal)}</h2><div class="modal-sub">从菜谱库选择一道菜</div><form id="quickPlanForm" class="form-grid"><label class="full">菜谱<select name="recipe_id">${state.data.recipes.map(r=>`<option value="${esc(r.id)}">${esc(r.name)} · ${esc(r.cuisine)}</option>`).join("")}</select></label><label>人数<input name="servings" type="number" min="1" value="2"></label><label>备注<input name="note"></label><div class="form-actions full"><button class="btn" type="button" data-close>取消</button><button class="btn primary" type="submit">安排</button></div></form>`);
  $("#quickPlanForm").onsubmit=async e=>{e.preventDefault();const f=new FormData(e.target);try{await api("mealplan",{method:"POST",body:{recipe_id:f.get("recipe_id"),date:d,meal,servings:f.get("servings"),note:f.get("note")}});closeModal();toast("已安排");await loadData()}catch(err){toast(err.message)}};
}
function openPantryForm(){
  if(!requireLogin())return;openModal(`<h2 id="modalTitle">添加冰箱库存</h2><form id="pantryForm" class="form-grid"><label class="full">食材名称<input name="name" list="materialNames" required><datalist id="materialNames">${state.data.materials.map(m=>`<option value="${esc(m.name)}"></option>`).join("")}</datalist></label><label>分类<input name="category" placeholder="如：蔬菜、蛋奶"></label><label>数量<input name="qty" type="number" min="0" step="0.1" value="1"></label><label>单位<input name="unit" value="个"></label><label>保质期<input name="expiry" type="date"></label><label class="full">备注<input name="note"></label><div class="form-actions full"><button class="btn" type="button" data-close>取消</button><button class="btn primary" type="submit">保存</button></div></form>`);
  $("#pantryForm").onsubmit=async e=>{e.preventDefault();const f=new FormData(e.target);try{await api("pantry",{method:"POST",body:Object.fromEntries(f)});closeModal();toast("库存已添加");await loadData()}catch(err){toast(err.message)}};
}
function openMaterialForm(){
  if(!requireLogin())return;openModal(`<h2 id="modalTitle">新增食材素材</h2><form id="materialForm" class="form-grid"><label>名称<input name="name" required></label><label>分类<input name="category" placeholder="如：蔬菜"></label><label>常见形态<input name="form" placeholder="如：鲜品"></label><label>保存建议<input name="storage" placeholder="如：冷藏 3 天"></label><label class="full">常备食材<input name="staple" type="checkbox" style="width:auto;margin-top:10px"></label><label class="full">可见范围<select name="visibility"><option value="private">仅自己可见（推荐）</option><option value="public">公开食材</option></select></label><div class="form-actions full"><button class="btn" type="button" data-close>取消</button><button class="btn primary" type="submit">保存</button></div></form>`);
  $("#materialForm").onsubmit=async e=>{e.preventDefault();const f=new FormData(e.target);try{await api("materials",{method:"POST",body:{name:f.get("name"),category:f.get("category"),form:f.get("form"),storage:f.get("storage"),staple:f.get("staple")==="on",visibility:f.get("visibility")}});closeModal();toast("食材已添加");await loadData()}catch(err){toast(err.message)}};
}
function openRecipeForm(){
  if(!requireLogin())return;openModal(`<h2 id="modalTitle">录入自家菜谱</h2><div class="modal-sub">食材每行一项，格式：名称｜数量｜单位｜备注</div><form id="recipeForm" class="form-grid"><label>菜名<input name="name" required></label><label>菜系<input name="cuisine" value="家常"></label><label>分类<select name="category"><option>荤菜</option><option>素菜</option><option>水产</option><option>汤羹</option><option>主食</option><option>凉菜</option><option>早餐</option></select></label><label>难度<select name="difficulty"><option>新手友好</option><option>有点讲究</option></select></label><label>耗时<input name="duration" value="30 分钟"></label><label>人数<input name="servings" type="number" min="1" value="2"></label><label class="full">简介<textarea name="description"></textarea></label><label class="full">食材<textarea name="ingredients" placeholder="鸡蛋｜3｜个｜" required></textarea></label><label class="full">步骤（每行一步）<textarea name="steps" placeholder="处理食材：洗净切块。&#10;烹饪：热锅下料，炒熟即可。" required></textarea></label><label class="full">关键提示<textarea name="tips"></textarea></label><label class="full">可见范围<select name="visibility"><option value="private">仅自己可见（推荐）</option><option value="public">公开菜谱</option></select></label><div class="form-actions full"><button class="btn" type="button" data-close>取消</button><button class="btn primary" type="submit">保存菜谱</button></div></form>`);
  $("#recipeForm").onsubmit=async e=>{e.preventDefault();const f=new FormData(e.target);const ingredients=[{group:"主料与调料",items:f.get("ingredients").split("\n").map(x=>x.trim()).filter(Boolean).map(line=>{const [name,qty,unit,note]=line.split(/[｜|]/).map(v=>v.trim());return {name,qty:Number(qty)||0,unit:unit||"适量",note:note||""}})}];const steps=f.get("steps").split("\n").map(x=>x.trim()).filter(Boolean).map((line,i)=>{const p=line.indexOf("：");return p>0?{t:line.slice(0,p),d:line.slice(p+1)}:{t:"步骤 "+(i+1),d:line}});try{await api("recipes",{method:"POST",body:{name:f.get("name"),cuisine:f.get("cuisine"),category:f.get("category"),difficulty:f.get("difficulty"),duration:f.get("duration"),servings:f.get("servings"),description:f.get("description"),ingredients,steps,tips:f.get("tips"),visibility:f.get("visibility")}});closeModal();toast("菜谱已保存");await loadData()}catch(err){toast(err.message)}};
}
function openImprove(id){
  if(!requireLogin())return;const r=state.data.recipes.find(x=>x.id===id);openModal(`<h2 id="modalTitle">记录菜谱改良</h2><div class="modal-sub">${esc(r.name)}</div><form id="improveForm" class="form-grid"><label class="full">改良标题<input name="title" placeholder="如：少辣版、空气炸锅版" required></label><label>日期<input name="improved_on" type="date" value="${new Date().toISOString().slice(0,10)}"></label><label></label><label class="full">食材调整<textarea name="ingredient_changes" placeholder="如：辣椒减半，增加 20 克洋葱"></textarea></label><label class="full">步骤或火候调整<textarea name="step_changes" placeholder="如：焖煮延长 3 分钟，最后收汁更久"></textarea></label><label class="full">口感结果<textarea name="taste" placeholder="如：更柔和，孩子愿意吃"></textarea></label><label class="full">可见范围<select name="visibility"><option value="private">仅自己可见（推荐）</option><option value="public">公开改良经验</option></select></label><div class="form-actions full"><button class="btn" type="button" data-close>取消</button><button class="btn primary" type="submit">保存改良</button></div></form>`);
  $("#improveForm").onsubmit=async e=>{e.preventDefault();const f=new FormData(e.target);try{await api("improvements",{method:"POST",body:{recipe_id:id,title:f.get("title"),improved_on:f.get("improved_on"),ingredient_changes:f.get("ingredient_changes"),step_changes:f.get("step_changes"),taste:f.get("taste"),visibility:f.get("visibility")}});closeModal();toast("改良已记录");await loadData();openRecipe(id)}catch(err){toast(err.message)}};
}
async function rate(id,rating){
  if(!requireLogin())return;const note=prompt("给这次下厨留句话（可留空）：","")||"";try{await api("feedback",{method:"POST",body:{recipe_id:id,rating,note,made_on:new Date().toISOString().slice(0,10),visibility:note?"private":"public"}});toast(rating==="up"?"已点赞，下次继续做":"已记录，下次按改良调整");await loadData();openRecipe(id)}catch(err){toast(err.message)}
}
async function toggleFavorite(id){
  if(!requireLogin())return;try{const r=await api("favorites",{method:"POST",body:{recipe_id:id}});toast(r.favorited?"已收藏":"已取消收藏");await loadData();if($("#modal").classList.contains("open"))openRecipe(id)}catch(err){toast(err.message)}
}
async function exportData(){try{const r=await fetch("/api/export",{headers:state.csrf?{"X-CSRF-Token":state.csrf}:{}});if(!r.ok)throw new Error("导出失败");const blob=await r.blob();const a=document.createElement("a");a.href=URL.createObjectURL(blob);a.download="bafang-caipu-backup.json";a.click();URL.revokeObjectURL(a.href);toast("备份已导出")}catch(e){toast(e.message)}}

document.addEventListener("click",async e=>{
  const close=e.target.closest("[data-close]");if(close){closeModal();return}
  const nav=e.target.closest("[data-view]");if(nav){e.preventDefault();showView(nav.dataset.view);return}
  const chip=e.target.closest("[data-cuisine]");if(chip){state.cuisine=chip.dataset.cuisine;populateFilters();renderRecipes();return}
  const btn=e.target.closest("[data-action]");if(!btn)return;const action=btn.dataset.action;const id=btn.dataset.id;
  if(action==="recipe")openRecipe(id);
  else if(action==="favorite")toggleFavorite(id);
  else if(action==="plan")openPlan(id);
  else if(action==="rate")rate(id,btn.dataset.rating);
  else if(action==="improve")openImprove(id);
  else if(action==="print")window.print();
  else if(action==="add-pantry")openPantryForm();
  else if(action==="add-material")openMaterialForm();
  else if(action==="add-recipe")openRecipeForm();
  else if(action==="quick-plan")openQuickPlan();
  else if(action==="export")exportData();
  else if(action==="logout"){try{await api("logout",{method:"POST"});state.csrf="";closeModal();await loadData();toast("已退出")}catch(err){toast(err.message)}}
  else if(action==="password")openPassword();
  else if(action==="delete-plan"){if(confirm("从三餐计划中移除？"))try{await api("mealplan/"+id,{method:"DELETE"});await loadData();toast("已移除")}catch(err){toast(err.message)}}
  else if(action==="delete-pantry"){if(confirm("删除这条库存？"))try{await api("pantry/"+id,{method:"DELETE"});await loadData();toast("库存已删除")}catch(err){toast(err.message)}}
});
$("#loginBtn").onclick=openLogin;$("#userBtn").onclick=openAccount;$("#exportBtn").onclick=exportData;
$("#recipeSearch").oninput=e=>{state.search=e.target.value;renderRecipes()};
$("#categoryFilter").onchange=e=>{state.category=e.target.value;renderRecipes()};
$("#difficultyFilter").onchange=e=>{state.difficulty=e.target.value;renderRecipes()};
$("#sortFilter").onchange=e=>{state.sort=e.target.value;renderRecipes()};
$("#materialSearch").oninput=e=>{state.materialSearch=e.target.value;renderMaterials()};
$("#materialCategory").onchange=e=>{state.materialCategory=e.target.value;renderMaterials()};
$("#planDate").value=new Date().toISOString().slice(0,10);
$("#modal").addEventListener("click",e=>{if(e.target.classList.contains("modal-backdrop"))closeModal()});
document.addEventListener("keydown",e=>{if(e.key==="Escape")closeModal()});
loadData();
