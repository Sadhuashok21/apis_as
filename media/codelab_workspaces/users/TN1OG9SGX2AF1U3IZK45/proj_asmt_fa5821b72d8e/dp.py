def f(n, dp):
    if n == 1 or n == 0:
        return n

    elif dp[n] != -1:
        return dp[n]
    else:
        dp[n] = f(n-1, dp) + f(n-2, dp)
        return dp[n]


dp = [-1] * 5
print(f(4, dp))


class Solution(object):
    def climbStairs(self, n):
        """
        :type n: int
        :rtype: int
        """

        dp = [-1] * n

        def f(n):
            if n == 0 or n == 1:
                return 1
            
        