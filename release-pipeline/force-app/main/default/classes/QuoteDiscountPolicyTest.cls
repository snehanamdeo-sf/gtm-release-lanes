@IsTest
private class QuoteDiscountPolicyTest {

    private static Quote newQuote(Decimal discount, Boolean approved) {
        Account a = new Account(Name = 'Test Co');
        insert a;
        Opportunity o = new Opportunity(
            Name = 'Test Deal', AccountId = a.Id,
            StageName = 'Prospecting', CloseDate = Date.today().addDays(30));
        insert o;
        Quote q = new Quote(
            Name = 'Test Quote', OpportunityId = o.Id, List_Amount__c = 10000,
            Discount__c = discount, Discount_Approved__c = approved);
        insert q;
        return [SELECT Discount__c, Net_Total__c FROM Quote WHERE Id = :q.Id];
    }

    @IsTest
    static void discountUnderCapIsKept() {
        Quote q = newQuote(20, false);
        Assert.areEqual(20, q.Discount__c.intValue());
        Assert.areEqual(8000, q.Net_Total__c.intValue());
    }

    @IsTest
    static void discountOverCapIsCut() {
        Quote q = newQuote(45, false);
        Assert.areEqual(QuoteDiscountPolicy.MAX_DISCOUNT.intValue(), q.Discount__c.intValue());
    }

    @IsTest
    static void approvedDiscountIsNeverCut() {
        Quote q = newQuote(45, true);
        Assert.areEqual(45, q.Discount__c.intValue());
    }

    @IsTest
    static void blankDiscountIsLeftBlank() {
        Quote q = newQuote(null, false);
        Assert.isNull(q.Discount__c);
    }
}
