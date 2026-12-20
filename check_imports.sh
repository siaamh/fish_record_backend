#!/bin/sh
set -e
python -c "from apps.billing.signals import write_subscription_log; print('signals OK')"
python -c "from apps.notifications.tasks import broadcast_announcement; print('notif tasks OK')"
python -c "from apps.billing.tasks import expire_trial; print('billing tasks OK')"
python -c "from apps.billing.log_views import SubscriptionLogView; print('log_views OK')"
python -c "from apps.billing.models import SubscriptionLog; print('SubscriptionLog model OK')"
echo "ALL IMPORTS OK"
