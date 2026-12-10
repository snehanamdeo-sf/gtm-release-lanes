/**
 * Caps the rep discount on a quote, every time the quote is saved.
 *
 * Rule: a discount above MAX_DISCOUNT is cut to MAX_DISCOUNT,
 * unless deal desk has approved it.
 *
 * The ledger's write-set parser reads this file: the assignment to
 * q.Discount__c below is how it learns this release can write
 * Quote.Discount__c.
 */
public with sharing class QuoteDiscountPolicy {
    public static final Decimal MAX_DISCOUNT = 30;

    public static void apply(List<Quote> quotes) {
        for (Quote q : quotes) {
            if (q.Discount__c == null || q.Discount_Approved__c) {
                continue;
            }
            if (q.Discount__c > MAX_DISCOUNT) {
                q.Discount__c = MAX_DISCOUNT;
            }
        }
    }
}
