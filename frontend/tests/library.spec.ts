import {test,expect} from "@playwright/test";
import {randomBytes} from "node:crypto";

test("upload, detect duplicates, compare a staged revision and publish",async({page})=>{
 test.skip(!process.env.ISOLATED_AUTH);
 await page.goto("/");
 await page.getByText("Create account").click();
 const password=randomBytes(20).toString("hex");
 await page.locator("#user").fill("library_"+randomBytes(6).toString("hex"));
 await page.locator("#password").fill(password);
 await page.locator("#confirm").fill(password);
 await page.locator("button[type=submit]").click();
 await page.getByRole("navigation").getByLabel("Documents").click();
 await page.getByRole("button",{name:"Upload document"}).click();
 await page.getByLabel("Choose file").setInputFiles({name:"DevOps.txt",mimeType:"text/plain",buffer:Buffer.from("DevOps policy")});
 await page.getByLabel("Who can access").selectOption("departments");
 await page.getByLabel("DevOps",{exact:true}).check();
 await page.getByText("Process document").click();
 await expect(page.getByText("Related or additional information")).toBeVisible();
 await expect(page.getByLabel("DevOps",{exact:true})).toBeChecked();
 await page.getByRole("button",{name:"Index separately"}).click();
 await expect(page.locator(".receipt")).toContainText("Access for DevOps");
 for(const value of ["25 days","30 days"]){
  await page.getByRole("button",{name:"Upload document"}).click();
  await page.getByLabel("Choose file").setInputFiles({name:"Update.txt",mimeType:"text/plain",buffer:Buffer.from(value)});
  await page.getByText("Process document").click();
  if(value==="25 days")await expect(page.locator(".receipt")).toContainText("Duplicate skipped");
 }
 await expect(page.getByText("Possible conflicting facts")).toBeVisible();
 await page.screenshot({path:"test-results/match.png"});
 await page.getByText("Save revision of Guide.txt").click();
 await expect(page.locator(".receipt")).toContainText("Revision staged");
 await page.locator(".doc summary").click();
 await page.getByText("Compare versions").click();
 await page.getByText("Run comparison").click();
 await expect(page.locator(".pair")).toContainText("30 days");
 await page.getByLabel("Close dialog").click();
 await page.setViewportSize({width:390,height:844});
 await page.screenshot({path:"test-results/documents.png",fullPage:true});
 await expect(page.locator("body")).toHaveJSProperty("scrollWidth",390);
 await page.getByRole("button",{name:"Publish revision"}).click();
 await page.getByRole("dialog").getByRole("button",{name:"Publish revision"}).click();
 await expect(page.getByText("Active · v2")).toBeVisible();
});

test("shared document is read-only and approval access is hidden for members",async({page})=>{
 await page.route("**/api/atlas/account",route=>route.fulfill({json:{username:"member",role_name:"member",permissions:["documents.read"],departments:[],chats:[],files:[]}}));
 await page.route("**/library/inventory",route=>route.fulfill({json:[{document_id:"1",version_id:"2",shared:true,filename:"Shared policy",source:"Shared policy",status:"active",version_number:1,chunks:3}]}));
 await page.goto("/?view=documents");
 await page.getByText("Shared policy",{exact:true}).click();
 await expect(page.locator(".revision")).toBeVisible();
 await expect(page.getByText(/Upload document|Manage access|Approvals|Publish revision/)).toHaveCount(0);
});

test("department access, effective dates and reviewer confirmation",async({page})=>{
 const member={username:"manager",role_name:"manager",permissions:["documents.read","documents.review","documents.publish","departments.share"],departments:["Support"],chats:[],files:[]};
 const item={document_id:"doc",version_id:"v",current_id:"v",version_number:1,visibility:"private",filename:"Policy.txt",source:"Policy.txt",status:"active",departments:[],recipients:[],chunks:1};
 await page.route("**/api/atlas/account",route=>route.fulfill({json:member}));
 const changes:Record<string,unknown>={};
 await page.route("**/library/**",route=>{
  const req=route.request(), op=new URL(req.url()).pathname.split("/").pop()!;
  if(req.method()==="POST")changes[op]=req.postDataJSON();
  const fixtures:Record<string,unknown>={inventory:[item],departments:[{id:"support",name:"Support"}],inbox:[{...item,id:"review",username:"author"}],preview:{chunks:["Policy preview"]}};
  return route.fulfill({json:fixtures[op]||{ok:true}});
 });
 await page.goto("/?view=documents");
 await page.locator(".doc summary").click();
 await page.getByText("Manage access").click();
 await page.getByLabel("Who can access").selectOption("departments");
 await page.getByLabel("Support").check();
 await page.getByText("Save changes").click();
 await expect(page.locator(".receipt")).toContainText("Manage access updated");
 expect(changes.sharing).toMatchObject({visibility:"departments",departments:["support"],recipients:[]});
 await page.locator(".doc summary").click();
 await page.getByText("Effective dates").click();
 await page.getByLabel("Effective from").fill("2027-02-01");
 await page.getByText("Save changes").click();
 await expect(page.locator(".receipt")).toContainText("Effective dates updated");
 expect(changes.validity).toEqual({effective_from:"2027-02-01",effective_until:null});
 await page.getByRole("navigation").getByLabel("Approvals").click();
 await page.getByText("Review revision").click();
 await expect(page.getByText("Policy preview")).toBeVisible();
 await page.getByLabel("Decision").selectOption("approve");
 await page.getByText("Confirm decision").click();
 await expect(page.locator(".receipt")).toContainText("approved and published");
 expect(changes.decision).toEqual({action:"approve",note:""});
});
