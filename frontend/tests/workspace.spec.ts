import {test,expect} from "@playwright/test";
import {randomBytes} from "node:crypto";

test("login, theme, validation and phone layout",async({page})=>{
 await page.goto("/");
 await expect(page.getByText("System online")).toBeVisible();
 await page.evaluate(()=>document.fonts.ready);
 await page.waitForTimeout(450);
 await page.screenshot({path:"test-results/login.png"});
 await page.getByLabel("Toggle color theme").click();
 await page.reload();
 await expect(page.locator("html")).toHaveAttribute("data-theme","dark");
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
   await page.getByLabel("Message Atlas").fill("What about next year?");
   await page.getByLabel("Message Atlas").press("Enter");
   await expect(page.locator(".reply")).toHaveCount(2);
   const draft=page.getByLabel("Message Atlas");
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
