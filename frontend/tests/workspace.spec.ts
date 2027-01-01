import {test,expect} from "@playwright/test";
import {randomBytes} from "node:crypto";

test("Google flows on the loopback IP offer localhost without starting OAuth",async({page,baseURL})=>{
 test.skip(baseURL!=="http://127.0.0.1:3000");
 let signedIn=false;
 await page.route("**/api/atlas/health",r=>r.fulfill({json:{google_enabled:true,online:true,status:"ready"}}));
 await page.route("**/api/atlas/account",r=>signedIn?r.fulfill({json:{
  username:"Example",role_name:"admin",departments:[],permissions:[],active_session_count:1,chats:[],files:[]
 }}):r.fulfill({status:401,json:{error:"Sign in"}}));
 await page.route("**/api/atlas/identities",r=>r.fulfill({json:{google_enabled:true,has_password:true}}));
 const link=page.getByRole("link",{name:"Open Synaptra on localhost"});
 await page.goto("/");
 await expect(link).toHaveAttribute("href","http://localhost:3000/");
 await expect(page.locator(".gis-slot iframe")).toHaveCount(0);
 await expect(page.locator("#password")).toBeEnabled();
 signedIn=true;
 await page.goto("/?view=profile");
 await page.getByRole("button",{name:"Link Google account"}).click();
 await expect(link).toHaveAttribute("href","http://localhost:3000/");
 await expect(page.locator(".gis-slot iframe")).toHaveCount(0);
});

test("login distinguishes a proxy denial from an application rejection",async({page})=>{
 await page.route("**/api/atlas/health",r=>r.fulfill({json:{online:true,status:"ready"}}));
 await page.route("**/api/atlas/account",r=>r.fulfill({status:401,json:{error:"Please sign in."}}));
 let blocked=true;
 await page.route("**/api/atlas/login",r=>blocked
  ?r.fulfill({status:401,contentType:"text/plain",body:"Unauthorized"})
  :r.fulfill({status:401,json:{error:"Incorrect username or password."}}));
 await page.goto("/");
 await expect(page.getByText("System online")).toBeVisible();
 await page.locator("#user").fill("fixture");
 await page.locator("#password").fill("fixture-only");
 const submit=page.locator("form.auth button[type=submit]");
 await submit.click();
 const alert=page.locator("form.auth [role=alert]");
 await expect(alert).toContainText("HTTP 401");
 blocked=false;
 await submit.click();
 await expect(alert).toContainText("Incorrect username or password.");
});

test("login, theme, validation and phone layout",async({page})=>{
 await page.goto("/");
 await expect(page.getByText("System online")).toBeVisible();
 await page.evaluate(()=>document.fonts.ready);
 await page.waitForTimeout(450);
 await page.screenshot({path:"test-results/login.png"});
 await expect(page.locator("html")).toHaveAttribute("data-theme","dark");
 await page.getByLabel("Toggle color theme").click();
 await page.reload();
 await expect(page.locator("html")).toHaveAttribute("data-theme","light");
 await page.setViewportSize({width:390,height:844});
 await page.getByText("Create account").click();
 await page.locator("#user").fill("test_user");
 await page.locator("#password").fill("short");
 await page.locator("#confirm").fill("short");
 await page.locator("button[type=submit]").click();
 await expect(page.locator("form [role=alert]")).toContainText("15 characters");
 await expect(page.locator("body")).toHaveJSProperty("scrollWidth",390);
 await page.screenshot({path:"test-results/mobile.png",fullPage:true});
});

test("member sidebar, conversation reader, mobile navigation and refresh",async({page})=>{
 await page.route("**/api/atlas/account",r=>r.fulfill({json:{
 username:"Siddu",role_name:"member",permissions:["chat.ask","documents.read"],departments:["Engineering"],active_session_count:2,auto_memory:true,
 chats:["How does Kubernetes autoscaling work?","Troubleshooting a pod on a worker node","What is the annual leave policy?"].map((title,i)=>({id:String(i+1),title})),
 files:[{filename:"Employee Handbook.pdf",chunks:42},{filename:"Kubernetes Guide.pdf",chunks:128}]
 }}));
 await page.route("**/api/atlas/thread?*",r=>r.fulfill({json:[{role:"assistant",content:"Test response"}]}));
 await page.goto("/");
 await expect(page.getByText("Welcome,", {exact:false})).toBeVisible();
 await expect(page.getByText("Administration")).toHaveCount(0);
 await page.evaluate(()=>document.fonts.ready);
 await page.waitForTimeout(450);
 await page.screenshot({path:"test-results/home.png"});
 await page.getByText("How does Kubernetes autoscaling work?").click();
 await expect(page.getByText("Test response")).toBeVisible();
 await page.keyboard.press("Escape");
 await page.setViewportSize({width:390,height:844});
 await page.getByLabel("Open navigation").click();
 await page.getByRole("dialog").getByLabel("My account").click();
 await page.reload();
 await expect(page.getByText("Automatic memory")).toBeVisible();
});

test("disposable FastAPI authentication",async({page,context})=>{
 test.skip(!process.env.ISOLATED_AUTH);
 const username="atlas_"+randomBytes(9).toString("hex");
 let password=randomBytes(20).toString("hex");
 await page.goto("/");
 for(const register of [true,false]){
  if(register){
   await page.getByText("Create account").click();
   await page.locator("#confirm").fill(password);
  }
  await page.locator("#user").fill(username);
  await page.locator("#password").fill(password);
  await page.locator("button[type=submit]").click();
  await expect(page.locator(".hero")).toContainText(username);
  expect((await context.cookies()).find(c=>c.name==="atlas_session")?.httpOnly).toBe(true);
  await page.reload();
  await expect(page.locator(".hero")).toContainText(username);
  if(register){
   await page.getByLabel("New chat",{exact:true}).click();
   await page.screenshot({path:"test-results/start.png"});
   await page.getByText("Explore a policy").click();
   const stream=page.waitForResponse(r=>r.url().endsWith("/ask"));
   await page.getByLabel("Send message").click();
   await expect(page.getByRole("status")).toContainText("Searching documents");
   await expect(page.locator(".reply strong").first()).toHaveText("Annual leave");
   await page.getByText("Save as experience").click();
   await expect(page.getByText("Saved to memory")).toBeVisible();
   expect(await (await stream).text()).not.toContain("thought_process");
   await page.reload();
   await page.getByText("Retrieved chunks (1)").click();
   await expect(page.locator(".passage")).toContainText("25 days");
   await page.getByLabel("Message Synaptra").fill("What about next year?");
   await page.getByLabel("Message Synaptra").press("Enter");
   await expect(page.locator(".reply")).toHaveCount(2);
   const draft=page.getByLabel("Message Synaptra");
   await page.route("**/api/atlas/ask",r=>r.fulfill({body:JSON.stringify({
     result:{status:"error",answer:"Document search is temporarily unavailable."}
   })+"\n"}),{times:1});
   await draft.fill("Recover my draft");
   await draft.press("Enter");
   await expect(page.locator(".notice[role=alert]")).toContainText("Document search");
   await expect(draft).toHaveValue("Recover my draft");
   await page.route("**/api/atlas/account",r=>r.fulfill({status:503,json:{error:"Unavailable"}}),{times:1});
   await page.evaluate(()=>window.dispatchEvent(new Event("pageshow")));
   await page.getByRole("button",{name:"Reconnect"}).click();
   await expect(page.getByRole("button",{name:"Reconnect"})).toHaveCount(0);
   await expect(draft).toHaveValue("Recover my draft");
   await draft.fill("Model cooldown fixture");
   await draft.press("Enter");
   await expect(page.locator(".notice[role=alert]")).toContainText("Try again in 7 seconds");
   await expect(draft).toHaveValue("Model cooldown fixture");
   const denied=page.waitForResponse(r=>r.url().endsWith("/ask"));
   await draft.fill("Fourth question");
   await draft.press("Enter");
   const limited=await denied;
   expect(limited.status()).toBe(429);
   expect(Number(limited.headers()["retry-after"])).toBeGreaterThan(0);
   await expect(page.locator(".notice[role=alert]")).toContainText("Request limit reached");
   await expect(draft).toHaveValue("Fourth question");
   await expect(page.locator(".reply")).toHaveCount(2);
   await page.reload();
   await expect(page.locator(".reply")).toHaveCount(2);
   await page.setViewportSize({width:390,height:844});
   await page.screenshot({path:"test-results/chat.png"});
   await page.getByLabel("Delete conversation").click();
   await page.getByText("Cancel").click();
   await page.setViewportSize({width:1380,height:840});
   await page.getByLabel("New chat",{exact:true}).click();
   await expect(page.locator(".starter")).toBeVisible();
  }
  if(register){
   await page.getByRole("navigation").getByLabel("My account").click();
   await page.getByRole("button",{name:"Change password"}).click();
   const dialog=page.getByRole("dialog");
   const next=randomBytes(22).toString("hex");
   await dialog.getByLabel("Current password").fill("incorrect");
   await dialog.getByLabel("New password",{exact:true}).fill(next);
   await dialog.getByLabel("Confirm new password").fill(next);
   await dialog.getByRole("button",{name:"Update password"}).click();
   await expect(dialog.getByRole("alert")).toContainText("Current password is incorrect");
   await dialog.getByLabel("Current password").fill(password);
   await dialog.getByRole("button",{name:"Update password"}).click();
   await expect(page.getByText(/Password changed/)).toBeVisible();
   password=next;
   await page.reload();
   await expect(page.getByText("Automatic memory")).toBeVisible();
  }
  await page.getByLabel("Sign out",{exact:true}).click();
  await expect(page.getByText("Welcome back")).toBeVisible();
  expect((await context.cookies()).some(c=>c.name==="atlas_session")).toBe(false);
 }
});

test("search chats and inspect passages on desktop and mobile",async({page})=>{
   await page.route("**/api/atlas/account",r=>r.fulfill({json:{
     username:"Demo",role_name:"member",permissions:["chat.ask","documents.read"],departments:["Engineering"],active_session_count:1,auto_memory:true,
     chats:[{id:"1",title:"Annual leave policy"},{id:"2",title:"Kubernetes autoscaling"}],files:[]
   }}));
   await page.route("**/api/atlas/thread?*",r=>r.fulfill({json:[
    {role:"user",content:"How many days of annual leave do employees get?"},
    {role:"assistant",content:"Employees are entitled to **25 days** of annual leave.",sources:["CONTENT: Employee Handbook.pdf\nEmployees are entitled to 25 days of annual leave.","CONTENT: Leave Policy.txt\nAnnual leave requests require manager approval."],steps:["Searching documents"],seconds:1.7,calls:2}
   ]}));
   await page.goto("/");
   await page.getByLabel("Search conversations").click();
   await page.getByLabel("Filter list").fill("annual");
   await page.getByRole("dialog").getByText("Annual leave policy").click();
   await page.reload();
   await expect(page.locator(".source-rail")).toBeVisible();
   await page.screenshot({path:"test-results/sources.png"});
   const rail=page.locator(".source-rail");
   await expect(rail).toContainText("25 days");
   await rail.getByLabel("Close sources").click();
   await expect(rail).toHaveCount(0);
   await page.setViewportSize({width:390,height:844});
   await page.locator(".source-count").click();
   await expect(page.getByRole("dialog")).toContainText("25 days");
   await page.getByLabel("Close sources").click();
   await page.setViewportSize({width:1440,height:900});
   await page.locator(".filenames").getByText("Leave Policy.txt").click();
   await expect(rail.locator("blockquote")).toContainText("manager approval");
});
