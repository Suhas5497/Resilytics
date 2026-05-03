class BayesianAdaptiveModel:
    """
    Stores and updates elasticity coefficients.
    Persist this model in DB for real SaaS.
    """

    def __init__(self):
        self.growth_coef_mean = 15.0
        self.growth_coef_var = 4.0

        self.revenue_coef_mean = 12.0
        self.revenue_coef_var = 3.0

    def update_growth_elasticity(self, observed_effect: float):

        prior_mean = self.growth_coef_mean
        prior_var = self.growth_coef_var
        likelihood_var = 2.0

        posterior_var = 1 / (1/prior_var + 1/likelihood_var)
        posterior_mean = posterior_var * (
            prior_mean/prior_var + observed_effect/likelihood_var
        )

        self.growth_coef_mean = posterior_mean
        self.growth_coef_var = posterior_var

    def update_revenue_elasticity(self, observed_effect: float):

        prior_mean = self.revenue_coef_mean
        prior_var = self.revenue_coef_var
        likelihood_var = 2.0

        posterior_var = 1 / (1/prior_var + 1/likelihood_var)
        posterior_mean = posterior_var * (
            prior_mean/prior_var + observed_effect/likelihood_var
        )

        self.revenue_coef_mean = posterior_mean
        self.revenue_coef_var = posterior_var

    def get_current_coefficients(self):

        return {
            "growth_coef": self.growth_coef_mean,
            "revenue_coef": self.revenue_coef_mean,
        }