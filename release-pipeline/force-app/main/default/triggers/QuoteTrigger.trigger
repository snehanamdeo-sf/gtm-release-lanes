// One trigger per object. Logic lives in classes so it can be tested and swapped.
trigger QuoteTrigger on Quote (before insert, before update) {
    QuoteDiscountPolicy.apply(Trigger.new);
}
