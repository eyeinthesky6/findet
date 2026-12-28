# Marketplaces and payment processors

**Whose money is it, and did the correct amount reach the correct account?** Establish whether the company sells its own goods, collects on behalf of sellers or does both. Keep buyer spend, seller liabilities, commission, taxes and own revenue distinct. Escalate unsettled principal versus agent treatment to the controller.

1. Follow order line, fulfilment, capture, refund, chargeback, fee, payout ID and bank reference. Check split orders, invalid retries, minor currency units, settlement dates, foreign exchange and failed payouts. Use [marketplace comparisons](../playbooks/process-reviews.md#choose-the-comparison) where gross, returns, fees and settlement are mapped.
2. For a seller, reconcile opening available balance plus settled sales less refunds, fees, deductions and new holds plus releases and verified adjustments, less transfers out, to closing available balance. Reconcile held balances separately. If the statement includes reserves in the total, holds only move balances internally. Match transfers to cleared bank receipts and identify in-transit batches. Trace a reinstated failed transfer once.
3. For a platform, reconcile each seller obligation from opening to closing after earned proceeds, fees, verified deductions and actual remittances. Check disbursement destination changes independently. Exclude money owed to others from available cash. A blank payout report needs a coverage check.

Hand [treasury](department-reviews.md#treasury) actual cash dates and [controls](department-reviews.md#controls) unexplained differences. Keep timing, disputed terms, current exposure and confirmed loss distinct. Show the verified cash bridge in a short line when settlement is in question. Identify prior holds released, new holds outstanding, the actual deposit and any remaining fee dispute. Recheck held funds against release terms and bank credits. An offset in a later period can clear the original event without creating a new sale.

Return the result, contrary evidence and next check to the [company review](business-models.md).
