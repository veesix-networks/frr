// SPDX-License-Identifier: GPL-2.0-or-later
/*
 * bgpd's YANG notifications.
 */

#ifndef _FRR_BGP_NB_NOTIFICATIONS_H_
#define _FRR_BGP_NB_NOTIFICATIONS_H_

struct peer;

extern const struct frr_yang_module_info frr_bgp_notif_info;

extern void bgp_notif_init(void);
extern void bgp_notif_end_of_rib(const struct peer *peer, afi_t afi, safi_t safi, bool received);

#endif /* _FRR_BGP_NB_NOTIFICATIONS_H_ */
