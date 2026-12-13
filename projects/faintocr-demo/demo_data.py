"""Offline demo sample, its annotation fixture and local explanations."""

# User-supplied annotation fixture; explanatory text is local demo data only.
SAMPLE = 'Only by calling our cherished assumptions into question can we approach the truth with intellectual humility.'
DEMO = {
    'sentences': [
        {
            'source': 'Only by calling our cherished assumptions into question can we approach the truth '
            'with intellectual humility.',
            'annotated': '<#S1>Only by <#E1>calling our <#W1>cherished</#W1> <#W2>assumptions</#W2> into '
            'question</#E1> can we</#S1> approach the truth with <#W3>intellectual</#W3> '
            '<#W4>humility</#W4>.',
            'annotations': [
                {
                    'id': 'S1',
                    'category': 'Inversion',
                    'canonical': 'Only <Adverbial> <Auxiliary> <Subject>',
                    'preview': {
                        'pos': 'Only + 状语置于句首的部分倒装',
                        'zh': '助动词或情态动词移到主语前',
                    },
                },
                {
                    'id': 'E1',
                    'category': 'Idioms & Conventional Expressions',
                    'canonical': 'call <Object> into question',
                    'preview': {
                        'zh': '质疑',
                        'en': 'to cast doubt on something',
                    },
                },
                {
                    'id': 'W1',
                    'category': 'Beyond Top 2000',
                    'canonical': 'cherish',
                    'preview': {
                        'ipa': '/ˈtʃɛrɪʃ/',
                        'pos': 'v. [T]',
                        'zh': '珍视',
                        'en': 'to hold something dear',
                    },
                },
                {
                    'id': 'W2',
                    'category': 'Beyond Top 2000',
                    'canonical': 'assumption',
                    'preview': {
                        'ipa': '/əˈsʌmpʃən/',
                        'pos': 'n. [C]',
                        'zh': '假设',
                        'en': 'a belief accepted without proof',
                    },
                },
                {
                    'id': 'W3',
                    'category': 'Beyond Top 2000',
                    'canonical': 'intellectual',
                    'preview': {
                        'ipa': '/ˌɪntəˈlɛktʃuəl/',
                        'pos': 'adj.',
                        'zh': '智力的，思维的',
                        'en': 'related to thinking and reasoning',
                    },
                },
                {
                    'id': 'W4',
                    'category': 'Beyond Top 2000',
                    'canonical': 'humility',
                    'preview': {
                        'ipa': '/hjuːˈmɪləti/',
                        'pos': 'n. [U]',
                        'zh': '谦逊',
                        'en': 'a modest view of your own importance',
                    },
                },
            ],
        }
    ]
}

DEMO_DETAILS = (
    {
        'grammar': {
            'name': 'Only + 状语置于句首的部分倒装',
            'rule': '强调必要条件时，把情态动词或助动词放在主语前。本句中 we can approach 变成 can we approach。',
            'pattern': 'Only by doing sth + can + 主语 + 动词原形',
            'examples': [
                {'en': 'Only by listening can we understand.', 'zh': '只有倾听，我们才能理解。'},
                {'en': 'Only by working together can we finish on time.', 'zh': '只有合作，我们才能按时完成。'},
            ],
        },
        'extension': {
            'name': '否定副词置于句首的部分倒装',
            'rule': '把 never 放在句首强调“从未”时，助动词移到主语前。一般过去时用 did，后面的动词用原形。',
            'pattern': 'Never + did + 主语 + 动词原形',
            'examples': [
                {'en': 'Never did I expect such a warm welcome.', 'zh': '我从未想到会受到如此热情的欢迎。'},
                {'en': 'Never did she doubt his honesty.', 'zh': '她从未怀疑过他的诚实。'},
            ],
        },
    },
    {
        'senses': [
            {
                'role': 'context',
                'ipa': '/kɑːl … ˈɪntə ˈkwɛstʃən/',
                'pos': 'idiom',
                'zh': '使人质疑某事的真实性或可靠性',
                'en': 'to make people doubt whether something is true or reliable',
                'phrases': [
                    {'en': 'call sth into question', 'zh': '质疑某事'},
                    {'en': 'call it into question', 'zh': '对其提出质疑（代词放在 call 后）'},
                ],
                'examples': [
                    {'en': 'The findings call his theory into question.', 'zh': '这些发现让人质疑他的理论。'},
                    {'en': 'A single error called the results into question.', 'zh': '一处错误就让结果受到质疑。'},
                ],
            },
        ],
        'core': {
            'word': 'question',
            'senses': [
                {
                    'role': 'context',
                    'ipa': '/ˈkwɛstʃən/',
                    'pos': 'n. [U]',
                    'zh': '怀疑，疑虑',
                    'en': 'doubt about whether something is true or certain',
                    'phrases': [
                        {'en': 'be in question', 'zh': '受到质疑'},
                        {'en': 'beyond question', 'zh': '毫无疑问'},
                    ],
                    'examples': [
                        {'en': 'His loyalty was never in question.', 'zh': '他的忠诚从未受到质疑。'},
                        {'en': 'Her talent is beyond question.', 'zh': '她的才华毋庸置疑。'},
                    ],
                },
                {
                    'role': 'distinctive',
                    'ipa': '/ˈkwɛstʃən/',
                    'pos': 'v. [T]',
                    'zh': '对……提出质疑',
                    'en': 'to express doubt about something',
                    'phrases': [
                        {'en': 'question a decision', 'zh': '质疑一项决定'},
                        {'en': 'question whether …', 'zh': '怀疑是否……'},
                    ],
                    'examples': [
                        {'en': 'Some players questioned the decision.', 'zh': '一些球员对这项决定提出了质疑。'},
                        {'en': 'I question whether this will work.', 'zh': '我怀疑这是否行得通。'},
                    ],
                },
                {
                    'role': 'common',
                    'ipa': '/ˈkwɛstʃən/',
                    'pos': 'n. [C]',
                    'zh': '问题，提问',
                    'en': 'something you ask to get information',
                    'phrases': [
                        {'en': 'ask a question', 'zh': '提一个问题'},
                        {'en': 'answer a question', 'zh': '回答问题'},
                    ],
                    'examples': [
                        {'en': 'May I ask a question?', 'zh': '我能提个问题吗？'},
                        {'en': 'He answered every question patiently.', 'zh': '他耐心地回答了每个问题。'},
                    ],
                },
            ],
        },
    },
    {
        'senses': [
            {
                'role': 'context',
                'ipa': '/ˈtʃɛrɪʃ/',
                'pos': 'v. [T]',
                'zh': '珍视，珍爱（信念或回忆等）',
                'en': 'to value a belief, memory or possession deeply',
                'phrases': [
                    {'en': 'cherish a belief', 'zh': '珍视一种信念'},
                    {'en': 'a cherished memory', 'zh': '一段珍贵的回忆'},
                ],
                'examples': [
                    {'en': 'We questioned our most cherished beliefs.', 'zh': '我们反思了自己最看重的信念。'},
                    {'en': 'She cherished the letters he sent her.', 'zh': '她珍藏着他寄来的信。'},
                ],
            },
            {
                'role': 'distinctive',
                'ipa': '/ˈtʃɛrɪʃ/',
                'pos': 'v. [T]',
                'zh': '长久怀有（希望或梦想）',
                'en': 'to keep a hope or dream alive for a long time',
                'phrases': [
                    {'en': 'cherish the hope that …', 'zh': '一直希望……'},
                    {'en': 'cherish a dream of doing sth', 'zh': '一直梦想做某事'},
                ],
                'examples': [
                    {'en': 'I still cherish the hope that he will return.', 'zh': '我依然盼望他能回来。'},
                    {'en': 'She cherished a dream of becoming a pilot.', 'zh': '她一直梦想成为飞行员。'},
                ],
            },
            {
                'role': 'common',
                'ipa': '/ˈtʃɛrɪʃ/',
                'pos': 'v. [T]',
                'zh': '疼爱，呵护（某人）',
                'en': 'to love someone and care for them tenderly',
                'phrases': [
                    {'en': 'love and cherish sb', 'zh': '深爱并呵护某人'},
                ],
                'examples': [
                    {'en': 'Her grandparents cherished her.', 'zh': '她的祖父母很疼爱她。'},
                    {'en': 'They made every child feel cherished.', 'zh': '他们让每个孩子都感到自己备受关爱。'},
                ],
            },
        ],
    },
    {
        'senses': [
            {
                'role': 'context',
                'ipa': '/əˈsʌmpʃən/',
                'pos': 'n. [C]',
                'zh': '假设，未经证实的看法',
                'en': 'a belief you accept as true without checking it',
                'phrases': [
                    {'en': 'make an assumption about sth', 'zh': '对某事作出假设'},
                    {'en': 'on the assumption that …', 'zh': '假定……'},
                ],
                'examples': [
                    {'en': 'We tested our assumptions.', 'zh': '我们检验了自己的假设。'},
                    {'en': 'I packed on the assumption that it would rain.', 'zh': '我按会下雨的情况收拾了行李。'},
                ],
            },
            {
                'role': 'distinctive',
                'ipa': '/əˈsʌmpʃən/',
                'pos': 'n. [U]',
                'zh': '承担（责任），接任（职务）',
                'en': 'the act of taking on a duty or position',
                'phrases': [
                    {'en': 'the assumption of responsibility', 'zh': '承担责任'},
                    {'en': 'the assumption of office', 'zh': '就职'},
                ],
                'examples': [
                    {'en': 'The vote marked her assumption of power.', 'zh': '这次投票标志着她开始掌权。'},
                    {'en': 'His assumption of office went smoothly.', 'zh': '他顺利就职。'},
                ],
            },
        ],
    },
    {
        'senses': [
            {
                'role': 'context',
                'ipa': '/ˌɪntəˈlɛktʃuəl/',
                'pos': 'adj.',
                'zh': '与思考、学习或推理有关的',
                'en': 'related to thinking, learning or reasoning',
                'phrases': [
                    {'en': 'intellectual curiosity', 'zh': '求知欲'},
                    {'en': 'intellectual humility', 'zh': '承认自己认识有限的谦逊态度'},
                ],
                'examples': [
                    {'en': 'The job demands intellectual curiosity.', 'zh': '这份工作要求有求知欲。'},
                    {'en': 'Chess is an intellectual challenge.', 'zh': '下棋是一项智力挑战。'},
                ],
            },
            {
                'role': 'common',
                'ipa': '/ˌɪntəˈlɛktʃuəl/',
                'pos': 'n. [C]',
                'zh': '知识分子',
                'en': 'someone who studies and discusses ideas',
                'phrases': [
                    {'en': 'a public intellectual', 'zh': '公共知识分子'},
                ],
                'examples': [
                    {'en': 'She became a leading intellectual.', 'zh': '她成为了有影响力的知识分子。'},
                    {'en': 'Young intellectuals met at the café.', 'zh': '年轻的知识分子在这家咖啡馆聚会。'},
                ],
            },
        ],
    },
    {
        'senses': [
            {
                'role': 'context',
                'ipa': '/hjuːˈmɪləti/',
                'pos': 'n. [U]',
                'zh': '谦逊，谦虚',
                'en': 'the quality of being modest about your abilities or importance',
                'phrases': [
                    {'en': 'show humility', 'zh': '表现出谦逊'},
                    {'en': 'have the humility to do sth', 'zh': '能放下身段做某事'},
                ],
                'examples': [
                    {'en': 'It takes humility to admit a mistake.', 'zh': '承认错误需要谦逊。'},
                    {'en': 'She accepted the award with humility.', 'zh': '她谦逊地接受了这项荣誉。'},
                ],
            },
        ],
    },
)
