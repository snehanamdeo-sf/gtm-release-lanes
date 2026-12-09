// Demo data: one account, one deal, four quotes. Mirrors the ledger's mock story.
// Safe to re-run: it deletes the previous demo account first.
delete [SELECT Id FROM Account WHERE Name = 'Acme Robotics (demo)'];

Account a = new Account(Name = 'Acme Robotics (demo)');
insert a;
Opportunity o = new Opportunity(
    Name = 'Acme fleet renewal (demo)', AccountId = a.Id,
    StageName = 'Negotiation/Review', CloseDate = Date.today().addDays(45));
insert o;

insert new List<Quote>{
    new Quote(Name = 'Q1', OpportunityId = o.Id, Status = 'Draft', List_Amount__c = 10000, Discount__c = 15),
    new Quote(Name = 'Q2', OpportunityId = o.Id, Status = 'Draft', List_Amount__c = 12000, Discount__c = 20),
    new Quote(Name = 'Q3', OpportunityId = o.Id, Status = 'Draft', List_Amount__c = 8000,  Discount__c = 5),
    new Quote(Name = 'Q4', OpportunityId = o.Id, Status = 'Draft', List_Amount__c = 20000, Discount__c = 25,
              Discount_Approved__c = true)
};
System.debug('Seeded 4 quotes on ' + o.Id);
