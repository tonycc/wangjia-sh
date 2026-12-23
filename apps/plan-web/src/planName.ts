/** 上游的户型名常常已经带有小区名。 */
export const planName = ({ community_name: community, name }: { community_name: string; name: string }) =>
  (name.includes(community) ? name : `${community} ${name}`).trim();
